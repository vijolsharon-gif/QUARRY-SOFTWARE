"""Image understanding for the weighbridge: number plates, paper slips/challans, indicator displays.

Providers (QMS_VISION_PROVIDER):
  auto      -> Claude vision if QMS_VISION_API_KEY is set, else offline Tesseract OCR  (default)
  claude    -> Anthropic vision API only (best accuracy, needs internet; the image is sent to Anthropic)
  tesseract -> fully offline OCR using the `tesseract` binary (free; weaker on hand-writing / 7-segment LEDs)

Everything returned is a *suggestion*: the UI pre-fills the form and the operator confirms.
"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
from typing import Optional

import httpx
from PIL import Image, ImageOps

from ..config import settings

MAX_BYTES = 10 * 1024 * 1024
STATE_CODES = set("AN AP AR AS BR CG CH DD DL DN GA GJ HP HR JH JK KA KL LA LD MH ML MN MP MZ NL OD OR PB PY RJ "
                  "SK TN TR TS UK UP UA WB".split())
_TO_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G", "4": "A"}
_TO_DIGIT = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6", "T": "7"}


_STATE_FIX = {"IN": "TN", "TM": "TN", "TH": "TN", "1N": "TN", "KI": "KL", "KT": "KL", "XA": "KA", "KR": "KA"}


class VisionError(Exception):
    pass


# =============================================================== parsers (pure, unit-tested)
def _fix(ch: str, want: str) -> tuple[str, int]:
    """Coerce an OCR char to letter/digit, returning (char, correction_cost)."""
    if want == "L":
        return (ch, 0) if ch.isalpha() else (_TO_LETTER.get(ch, ""), 1)
    return (ch, 0) if ch.isdigit() else (_TO_DIGIT.get(ch, ""), 1)


def parse_plate(text: str) -> list[dict]:
    """All plausible Indian registration numbers in OCR text, best first: [{number, confidence}]."""
    found: dict[str, float] = {}
    chunks = [re.sub(r"[^A-Z0-9]", "", ln.upper()) for ln in re.split(r"[\n\r]+", text)]
    chunks.append(re.sub(r"[^A-Z0-9]", "", text.upper()))
    for comp in chunks:
        for m in re.finditer(r"\d{2}BH\d{4}[A-Z]{2}", comp):                      # Bharat series
            found[m.group()] = max(found.get(m.group(), 0), 0.9)
        for start in range(len(comp)):
            for r in (2, 1):
                for k in (2, 1, 3):
                    n = 2 + r + k + 4
                    s = comp[start:start + n]
                    if len(s) < n:
                        continue
                    shape = "L" * 2 + "D" * r + "L" * k + "D" * 4
                    out, cost = "", 0
                    for ch, want in zip(s, shape):
                        c, cc = _fix(ch, want)
                        if not c:
                            out = ""
                            break
                        out, cost = out + c, cost + cc
                    if out and out[:2] not in STATE_CODES and out[:2] in _STATE_FIX:      # e.g. OCR reads TN as IN
                        out, cost = _STATE_FIX[out[:2]] + out[2:], cost + 1
                    if not out or out[:2] not in STATE_CODES or cost > 3:
                        continue
                    leftover = len(comp) - n if len(comp) <= 12 else 0     # plate-like line: use all its characters
                    conf = max(0.3, 0.95 - 0.1 * cost - (0.05 if r == 1 else 0) - 0.2 * min(leftover, 2))
                    found[out] = max(found.get(out, 0), conf)
    return [{"number": n, "confidence": round(c, 2)} for n, c in sorted(found.items(), key=lambda kv: -kv[1])]


_DIGITISH = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6"}


def _digits(tok: str) -> Optional[int]:
    tok = "".join(_DIGITISH.get(c, c) for c in tok.upper())
    return int(tok) if tok.isdigit() else None


def parse_indicator(text: str) -> Optional[dict]:
    """Weight in kg from an indicator/ticket photo. Prefers a number next to 'kg'/'t'; letter-for-digit OCR errors
    (O, Q, D, I, S, B...) are corrected; a token that still contains stray letters is rejected instead of truncated."""
    t = text.replace(",", "")
    cands = []
    for num, unit in re.findall(r"(\d{2,6}(?:\.\d+)?)\s*(kg|kgs|t|tons?|tonnes?)\b", t, re.I):
        v = float(num) * (1000 if unit.lower().startswith("t") else 1)
        if 50 <= v <= 200000:
            cands.append((v, 0.85))
    if not cands:
        for tok in re.findall(r"(?<![A-Za-z0-9.])([0-9OQDILSBZG]{3,7})(?![A-Za-z0-9.])", t.upper()):
            v = _digits(tok)
            if v is not None and 100 <= v <= 200000 and re.search(r"\d", tok):
                cands.append((float(v), 0.5))
    if not cands:
        return None
    v, c = max(cands, key=lambda x: (x[1], x[0]))
    return {"weight_kg": int(round(v)), "confidence": c}


_LABELS = {
    "vehicle": r"(?:vehicle|veh|lorry|truck|tipper)(?:\s*(?:no|number|nos?))?",
    "driver": r"driver(?:\s*name)?",
    "customer": r"(?:customer|party|buyer|consignee|sold\s*to|bill\s*to|name\s*of\s*(?:the\s*)?(?:customer|party))",
    "material": r"(?:material|item|product|goods|commodity|description)",
    "destination": r"(?:destination|deliver(?:y)?\s*to|site|place|location)",
    "gross": r"gross(?:\s*(?:wt|weight))?",
    "tare": r"tare(?:\s*(?:wt|weight))?",
    "net": r"net(?:\s*(?:wt|weight))?",
    "quantity": r"(?:qty|quantity)",
}


def _kg(value: str) -> Optional[int]:
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(kg|kgs|t|tons?|tonnes?)?", value, re.I)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    if m.group(2) and m.group(2).lower().startswith("t"):
        v *= 1000
    return int(round(v)) if 0 < v <= 200000 else None


def parse_slip(text: str) -> dict:
    """Key: value extraction from a printed/handwritten slip, challan or ticket."""
    f: dict = {}
    for line in re.split(r"[\n\r]+", text):
        m = re.match(r"^\s*([A-Za-z][A-Za-z .]{1,24}?)\s*[:\-=]\s*(.+?)\s*$", line)
        if not m:
            continue
        label, val = m.group(1).lower(), m.group(2).strip()
        for key, pat in _LABELS.items():
            if re.fullmatch(pat, label.strip(), re.I) or re.match(pat + r"\b", label.strip(), re.I) and len(label) < 22:
                if key in ("gross", "tare", "net", "quantity"):
                    kg = _kg(val)
                    if kg is not None:
                        f[{"quantity": "net_kg"}.get(key, key + "_kg")] = kg
                elif key == "vehicle":
                    p = parse_plate(val)
                    f["vehicle_number"] = p[0]["number"] if p else re.sub(r"[\s\-]", "", val.upper())
                elif key not in f:
                    f[key] = val
                break
    gst = re.search(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", text.upper())
    if gst:
        f["gstin"] = gst.group()
    ph = re.search(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{9})(?!\d)", text)
    if ph:
        f["phone"] = ph.group(1)
    if "vehicle_number" not in f:
        p = parse_plate(text)
        if p:
            f["vehicle_number"] = p[0]["number"]
    return f


# =============================================================== OCR (offline) provider
def tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def _langs() -> str:
    try:
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=10).stdout
        return "eng+tam" if "tam" in out.split() else "eng"
    except Exception:
        return "eng"


def _prep(raw: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(raw))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception:
        raise VisionError("That file is not a readable image (use JPG or PNG)")
    if max(img.size) > 2200:
        img.thumbnail((2200, 2200))
    return img


def _variants(img: Image.Image, plate_mode: bool) -> list[Image.Image]:
    g = ImageOps.autocontrast(ImageOps.grayscale(img))
    if g.width < 1400:
        s = 1400 / g.width
        g = g.resize((int(g.width * s), int(g.height * s)), Image.LANCZOS)
    mean = sum(g.resize((32, 32)).getdata()) / 1024
    bw = g.point(lambda p: 255 if p > mean else 0)
    out = [g, bw, ImageOps.invert(bw)]
    if plate_mode:
        out.append(g.crop((0, int(g.height * .35), g.width, g.height)))      # lower part of a truck photo
    return out


def _yellow_plate_crop(img: Image.Image) -> Optional[Image.Image]:
    """Crop the largest yellow rectangle (Indian commercial plates are black-on-yellow). None if not found."""
    try:
        import numpy as np
    except ImportError:
        return None
    small = img.copy()
    small.thumbnail((640, 640))
    a = np.asarray(small, dtype=np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mask = (r > 170) & (g > 130) & (b < 110) & (r - b > 90)
    ys, xs = np.where(mask)
    if len(xs) < 150:
        return None
    # densest horizontal band of yellow pixels -> plate row; bound by percentile to ignore stray pixels
    x0, x1, y0, y1 = np.percentile(xs, 0.5), np.percentile(xs, 99.5), np.percentile(ys, 0.5), np.percentile(ys, 99.5)
    if (x1 - x0) < 25 or (y1 - y0) < 8 or (x1 - x0) / max(1, (y1 - y0)) < 1.5:
        return None
    sc = img.width / small.width
    box = (int(max(0, x0 - 12) * sc), int(max(0, y0 - 10) * sc), int(min(small.width, x1 + 12) * sc), int(min(small.height, y1 + 10) * sc))
    return img.crop(box)


def _ocr(img: Image.Image, psm: int, whitelist: Optional[str] = None, lang: str = "eng") -> str:
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "in.png")
        img.save(p)
        cmd = ["tesseract", p, "stdout", "--psm", str(psm), "-l", lang]
        if whitelist:
            cmd += ["-c", f"tessedit_char_whitelist={whitelist}"]
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=25).stdout
        except subprocess.TimeoutExpired:
            return ""


def analyze_tesseract(raw: bytes, kind: str) -> dict:
    if not tesseract_available():
        raise VisionError("Offline OCR is not installed (apt install tesseract-ocr) and no QMS_VISION_API_KEY is set")
    img = _prep(raw)
    lang, warnings = _langs(), []
    texts, plates, votes_p = [], {}, {}
    crop = _yellow_plate_crop(img) if kind in ("auto", "vehicle") else None
    if crop is not None:                                         # focused single-line OCR on the plate itself
        for v in _variants(crop, plate_mode=False)[:3]:
            for psm in (7, 8):
                t = _ocr(v, psm, "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ", lang="eng")
                texts.append(t)
                for p in parse_plate(t)[:2]:
                    plates[p["number"]] = max(plates.get(p["number"], 0), p["confidence"] + 0.03)
                    votes_p[p["number"]] = votes_p.get(p["number"], 0) + 1
    for v in ([] if plates and max(plates.values()) >= 0.9 else _variants(img, plate_mode=kind in ("auto", "vehicle"))):
        for psm in (6, 11):
            t = _ocr(v, psm, lang=lang)
            texts.append(t)
            for p in parse_plate(t)[:2]:
                plates[p["number"]] = max(plates.get(p["number"], 0), p["confidence"])
                votes_p[p["number"]] = votes_p.get(p["number"], 0) + 1
        if plates and max(plates.values()) >= 0.9 and kind == "vehicle":
            break
    text = "\n".join(texts)
    slip = parse_slip(max(texts, key=lambda t: len(re.findall(r":", t)), default=""))
    ind = None
    if kind in ("auto", "indicator") and not (plates and kind == "auto") and \
            not (kind == "auto" and sum(k in slip for k in ("customer", "material", "driver", "gross_kg", "net_kg")) >= 2):
        votes: dict[int, int] = {}
        for v in _variants(img, plate_mode=False):                 # digit-only OCR: cannot emit letters like Q/O
            for psm in (7, 13):
                t = _ocr(v, psm, "0123456789.kgKGt ")
                texts.append(t)
                r = parse_indicator(t)
                if r:
                    votes[r["weight_kg"]] = votes.get(r["weight_kg"], 0) + 1
        for t in texts[:6]:
            r = parse_indicator(t)
            if r:
                votes[r["weight_kg"]] = votes.get(r["weight_kg"], 0) + 1
        if votes:
            val, n = max(votes.items(), key=lambda kv: kv[1])
            total = sum(votes.values())
            ind = {"weight_kg": val, "confidence": round(0.5 + 0.4 * n / total, 2) if n >= 2 else 0.4}
            if len(votes) > 1:
                warnings.append(f"OCR readings disagree ({sorted(votes)}) - compare with the display before using")
    if kind == "auto":
        kind = "slip" if sum(k in slip for k in ("customer", "material", "driver", "destination", "gross_kg", "net_kg")) >= 2 \
            else "vehicle" if plates else "indicator" if ind else "slip"
    fields: dict = {}
    conf = 0.0
    if kind == "vehicle":
        if plates:
            rank = sorted(plates.items(), key=lambda kv: (-votes_p.get(kv[0], 0), -kv[1]))   # most-agreed reading wins
            best = rank[0]
            fields["vehicle_number"], conf = best
            alts = [n for n, c in rank if n != best[0] and len(n) == len(best[0])][:3]
            if alts:
                fields["alternatives"] = alts
        else:
            warnings.append("No number plate found - move closer, avoid glare, or type the number")
    elif kind == "indicator":
        if ind:
            fields["weight_kg"], conf = ind["weight_kg"], ind["confidence"]
            warnings.append("Weight read from a photo is only a suggestion; saving it as a ticket weight needs the manager PIN")
        else:
            warnings.append("No weight found - LED/7-segment displays need QMS_VISION_API_KEY (Claude vision)")
    else:
        fields = slip
        if plates and "vehicle_number" not in fields:
            fields["vehicle_number"] = max(plates.items(), key=lambda kv: (votes_p.get(kv[0], 0), kv[1]))[0]
        conf = min(0.85, 0.35 + 0.1 * len(fields)) if fields else 0.0
        if not fields:
            warnings.append("Could not read any fields from this slip")
    if conf and conf < 0.6:
        warnings.append("Low confidence - please check every filled field")
    return {"provider": "tesseract", "kind": kind, "fields": fields, "confidence": round(conf, 2),
            "warnings": warnings, "raw_text": text.strip()[:3000]}


# =============================================================== Claude vision provider
_PROMPT = """You read images for a stone quarry weighbridge in Tamil Nadu, India. The image is one of:
 - "vehicle": photo of a truck/tipper (read the registration plate),
 - "slip": a paper weighment slip, challan, delivery note or invoice (printed or handwritten, English and/or Tamil),
 - "indicator": photo of a weighbridge weight indicator display.
{hint}
Return ONLY a JSON object, no prose, with exactly these keys (use null when not visible - never guess):
{{"kind": "vehicle|slip|indicator", "vehicle_number": "e.g. TN72AB1234, no spaces", "driver": str|null,
 "customer": str|null, "material": str|null, "destination": str|null, "gross_kg": int|null, "tare_kg": int|null,
 "net_kg": int|null, "weight_kg": int|null (indicator display reading in kg), "phone": str|null, "gstin": str|null,
 "confidence": number 0-1, "notes": "anything unclear, e.g. blurred digits"}}
Convert tonnes to kg. Transliterate Tamil names to English if you can, keeping the original if unsure."""


def analyze_claude(raw: bytes, kind: str) -> dict:
    img = _prep(raw)
    buf = io.BytesIO()
    img.thumbnail((1800, 1800))
    img.save(buf, "JPEG", quality=88)
    hint = "" if kind == "auto" else f'The operator says this is a "{kind}" image.'
    body = {"model": settings.vision_model, "max_tokens": 700, "messages": [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.b64encode(buf.getvalue()).decode()}},
        {"type": "text", "text": _PROMPT.format(hint=hint)}]}]}
    try:
        r = httpx.post("https://api.anthropic.com/v1/messages", json=body, timeout=45,
                       headers={"x-api-key": settings.vision_api_key, "anthropic-version": "2023-06-01"})
        r.raise_for_status()
        txt = "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")
    except httpx.HTTPStatusError as e:
        raise VisionError(f"Claude vision API error {e.response.status_code}")
    except httpx.HTTPError:
        raise VisionError("Claude vision API unreachable (no internet?)")
    m = re.search(r"\{.*\}", txt, re.S)
    try:
        d = json.loads(m.group()) if m else {}
    except json.JSONDecodeError:
        d = {}
    if not d:
        raise VisionError("Claude vision returned an unreadable answer")
    fields = {k: d[k] for k in ("vehicle_number", "driver", "customer", "material", "destination", "gross_kg",
                                "tare_kg", "net_kg", "weight_kg", "phone", "gstin") if d.get(k) not in (None, "", 0)}
    if "vehicle_number" in fields:
        fields["vehicle_number"] = re.sub(r"[^A-Z0-9]", "", str(fields["vehicle_number"]).upper())
    for k in ("gross_kg", "tare_kg", "net_kg", "weight_kg"):
        if k in fields:
            try:
                fields[k] = int(float(fields[k]))
            except (TypeError, ValueError):
                fields.pop(k)
    warnings = [d["notes"]] if d.get("notes") else []
    if "weight_kg" in fields:
        warnings.append("Weight read from a photo is only a suggestion; saving it as a ticket weight needs the manager PIN")
    conf = float(d.get("confidence") or 0.7)
    if conf < 0.6:
        warnings.append("Low confidence - please check every filled field")
    return {"provider": "claude", "kind": d.get("kind") if d.get("kind") in ("vehicle", "slip", "indicator") else (kind if kind != "auto" else "slip"),
            "fields": fields, "confidence": round(conf, 2), "warnings": warnings, "raw_text": ""}


def analyze(raw: bytes, kind: str = "auto") -> dict:
    if len(raw) > MAX_BYTES:
        raise VisionError("Image is larger than 10 MB")
    prov = settings.vision_provider
    if prov == "claude" or (prov == "auto" and settings.vision_api_key):
        if not settings.vision_api_key:
            raise VisionError("QMS_VISION_API_KEY is not set")
        try:
            return analyze_claude(raw, kind)
        except VisionError as e:
            if prov == "auto" and tesseract_available():      # internet down -> keep working offline
                res = analyze_tesseract(raw, kind)
                res["warnings"].insert(0, f"{e} - used offline OCR instead")
                return res
            raise
    return analyze_tesseract(raw, kind)
