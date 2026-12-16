import io
import os

import httpx
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.config import settings
from app.db import SessionLocal
from app.models import AuditLog
from app.services import vision

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
needs_ocr = pytest.mark.skipif(not vision.tesseract_available() or not os.path.exists(FONT),
                               reason="tesseract binary / DejaVu font not available")


def slip_png() -> bytes:
    im = Image.new("RGB", (900, 800), "white")
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(FONT, 40)
    for i, ln in enumerate(["DELIVERY SLIP", "Vehicle No: TN 72 AB 1234", "Party: Sri Murugan Constructions",
                            "Material: 20mm metal", "Driver: Selvam", "Destination: Tenkasi", "Gross Wt: 27500 kg"]):
        d.text((50, 40 + i * 80), ln, fill=(20, 20, 20), font=f)
    b = io.BytesIO(); im.save(b, "PNG")
    return b.getvalue()


def post(client, H, raw, kind="auto", role="operator", name="x.png"):
    return client.post("/api/vision/analyze", headers=H[role], files={"file": (name, raw, "image/png")}, data={"kind": kind})


# ---------------------------------------------------------------- pure parsers
def test_plate_parser_fixes_ocr_confusions():
    assert vision.parse_plate("TN 72 AB 1234")[0]["number"] == "TN72AB1234"
    assert vision.parse_plate("TN 72 A8 12O4")[0]["number"] == "TN72AB1204"      # 8->B, O->0
    assert vision.parse_plate("IN 72 AB 1234")[0]["number"] == "TN72AB1234"      # I read for T
    assert vision.parse_plate("KL07CD0099 / HELLO")[0]["number"] == "KL07CD0099"
    assert vision.parse_plate("hello world 12") == []


def test_indicator_parser_never_truncates_digits():
    assert vision.parse_indicator("GROSS 27,500 kg")["weight_kg"] == 27500
    assert vision.parse_indicator("Net 18.5 t")["weight_kg"] == 18500
    assert vision.parse_indicator("02750Q")["weight_kg"] == 27500               # Q is a misread 0, not a cut-off
    assert vision.parse_indicator("12 34") is None


def test_slip_parser_extracts_labelled_fields():
    f = vision.parse_slip("Vehicle No: TN 72 AB 1234\nParty: Kumar Ready Mix\nMaterial: M sand\nNet: 18.5 t\n"
                          "GSTIN 33AABCS1234A1Z5 Ph 98400 00002")
    assert f["vehicle_number"] == "TN72AB1234" and f["customer"] == "Kumar Ready Mix"
    assert f["net_kg"] == 18500 and f["gstin"] == "33AABCS1234A1Z5"


# ---------------------------------------------------------------- API with offline OCR
@needs_ocr
def test_slip_image_fills_and_matches_masters(client, H, ids):
    r = post(client, H, slip_png())
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["kind"] == "slip" and j["provider"] == "tesseract"
    m = j["matches"]
    assert m["vehicle"]["registered"] and m["vehicle"]["id"] == ids["veh"]["TN72AB1234"]
    assert m["customer"]["name"] == "Sri Murugan Constructions" and m["customer"]["id"]
    assert m["material"]["id"] == ids["mat"]["20MM"]
    assert m["driver"]["name"] == "Selvam" and m["destination"]["name"] == "Tenkasi"
    assert j["fields"]["gross_kg"] == 27500
    with SessionLocal() as db:                                                   # every scan is audit-logged
        assert db.query(AuditLog).filter(AuditLog.action == "image_scan", AuditLog.record_id == j["scan_id"]).count() == 1


@needs_ocr
def test_camera_plate_reading_end_to_end(client, H, ids, monkeypatch):
    monkeypatch.setattr(settings, "camera_sim_plate", "TN72CD5678")
    r = client.post("/api/vision/from-camera?cam=front", headers=H["operator"])
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["kind"] == "vehicle" and j["fields"]["vehicle_number"] == "TN72CD5678"
    assert j["matches"]["vehicle"]["registered"]


@needs_ocr
def test_unregistered_plate_is_reported_not_created(client, H, monkeypatch):
    monkeypatch.setattr(settings, "camera_sim_plate", "TN99ZZ9999")
    j = client.post("/api/vision/from-camera?cam=rear", headers=H["operator"]).json()
    v = j["matches"]["vehicle"]
    assert v["number"] == "TN99ZZ9999" and v["registered"] is False and v["id"] is None
    assert not any(x["number"] == "TN99ZZ9999" for x in client.get("/api/vehicles", headers=H["manager"]).json())


# ---------------------------------------------------------------- Claude provider (mocked) + fallback
class _Resp:
    def __init__(self, payload): self._p = payload
    def raise_for_status(self): pass
    def json(self): return self._p


def test_claude_provider_maps_fields_and_matches(client, H, ids, monkeypatch):
    monkeypatch.setattr(settings, "vision_api_key", "test-key")
    sent = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.update(url=url, headers=headers, body=json)
        return _Resp({"content": [{"type": "text", "text": '```json\n{"kind":"slip","vehicle_number":"TN 72 CD 5678",'
                                   '"customer":"Kumar Ready Mix Pvt","material":"M-Sand","driver":null,"destination":"Nagercoil",'
                                   '"gross_kg":"26000","net_kg":17000,"confidence":0.93,"notes":"tare smudged"}\n```'}]})
    monkeypatch.setattr(vision.httpx, "post", fake_post)
    r = post(client, H, slip_png() if os.path.exists(FONT) else _tiny())
    assert r.status_code == 200, r.text
    j = r.json()
    assert sent["url"].startswith("https://api.anthropic.com") and sent["headers"]["x-api-key"] == "test-key"
    assert sent["body"]["messages"][0]["content"][0]["type"] == "image"
    assert j["provider"] == "claude" and j["fields"]["vehicle_number"] == "TN72CD5678" and j["fields"]["gross_kg"] == 26000
    assert j["matches"]["material"]["id"] == ids["mat"]["MSAND"]
    assert j["matches"]["customer"]["name"] == "Kumar Ready Mix"
    assert "tare smudged" in j["warnings"]


def _tiny():
    b = io.BytesIO(); Image.new("RGB", (200, 100), "white").save(b, "PNG"); return b.getvalue()


@needs_ocr
def test_offline_fallback_when_claude_unreachable(client, H, monkeypatch):
    monkeypatch.setattr(settings, "vision_api_key", "test-key")

    def boom(*a, **k): raise httpx.ConnectError("no internet")
    monkeypatch.setattr(vision.httpx, "post", boom)
    j = post(client, H, slip_png()).json()
    assert j["provider"] == "tesseract" and "offline OCR" in j["warnings"][0]
    assert j["fields"]["vehicle_number"] == "TN72AB1234"


# ---------------------------------------------------------------- guards
def test_permissions_and_bad_input(client, H):
    assert post(client, H, _tiny(), role="accountant").status_code == 403
    assert client.post("/api/vision/analyze", files={"file": ("a.png", _tiny(), "image/png")}).status_code == 401
    r = post(client, H, b"this is not an image", name="x.txt")
    assert r.status_code == 422 and "image" in r.text.lower()
    assert client.get("/api/vision/status", headers=H["operator"]).json()["provider"] in ("tesseract", "claude")
