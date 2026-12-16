"""Snapshot capture. 'simulator' draws a placeholder JPEG; 'opencv' grabs a frame from USB/IP/RTSP."""
import os
from datetime import datetime

from ..config import settings


def _font(size):
    from PIL import ImageFont
    for f in ("DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _simulate(path, label):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (640, 360), (38, 45, 52))
    d = ImageDraw.Draw(img)
    if settings.camera_sim_plate:           # demo/testing: lets plate auto-fill be tried without a real camera
        d.rectangle([110, 215, 530, 295], fill=(250, 200, 20), outline=(0, 0, 0), width=3)
        d.text((125, 237), settings.camera_sim_plate.upper(), fill=(0, 0, 0), font=_font(40))
    d.rectangle([20, 20, 620, 340], outline=(120, 160, 190), width=3)
    d.text((40, 40), "SIMULATED CAMERA", fill=(200, 220, 235))
    d.text((40, 70), label, fill=(255, 255, 255))
    d.text((40, 100), datetime.now().strftime("%d-%m-%Y %H:%M:%S"), fill=(180, 200, 210))
    img.save(path, "JPEG", quality=80)


def _opencv(path, source):
    import cv2
    cap = cv2.VideoCapture(int(source) if source.isdigit() else source)
    try:
        ok, frame = cap.read()
        if not ok:
            raise RuntimeError("camera returned no frame")
        cv2.imwrite(path, frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    finally:
        cap.release()


def capture(site_code: str, ticket_no: str, stage: str, cam: str) -> str | None:
    """Returns the path relative to data_dir, or None if capture failed (never blocks weighing)."""
    rel = os.path.join("photos", site_code, datetime.now().strftime("%Y%m%d"),
                       f"{ticket_no.replace('/', '-')}_{stage}_{cam}.jpg")
    full = os.path.join(settings.data_dir, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    try:
        if settings.camera_mode == "opencv":
            _opencv(full, settings.camera_front if cam == "front" else settings.camera_rear)
        else:
            _simulate(full, f"{ticket_no} | {stage} | {cam}")
        return rel
    except Exception:
        return None


def snapshot_bytes(cam: str) -> bytes:
    """One live frame as JPEG bytes (for on-demand plate reading). Raises RuntimeError on failure."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "snap.jpg")
        if settings.camera_mode == "opencv":
            _opencv(p, settings.camera_front if cam == "front" else settings.camera_rear)
        else:
            _simulate(p, f"live | {cam}")
        with open(p, "rb") as f:
            return f.read()
