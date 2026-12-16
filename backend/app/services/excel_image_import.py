"""Extract tabular data from an uploaded Excel screenshot/photo, classify it, summarize for the owner, and auto-fill."""
import io
import json
import os
import re
import subprocess
import tempfile
from typing import Optional

from fastapi import HTTPException
from openpyxl import Workbook
from PIL import Image

from . import excel_store


def _ocr_windows(image_path: str) -> str:
    """Use built-in Windows 10/11 WinRT OCR (free, offline, zero extra packages)."""
    ps = (
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
        "$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]; "
        "$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]; "
        "$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]; "
        "function Await($op, $t) { "
        "  $m = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod } | Select-Object -First 1; "
        "  $g = $m.MakeGenericMethod($t); $task = $g.Invoke($null, @($op)); $task.Wait(); return $task.Result "
        "}; "
        f"$f = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{image_path}')) ([Windows.Storage.StorageFile]); "
        "$s = Await ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]); "
        "$d = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder]); "
        "$bmp = Await ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]); "
        "$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages(); "
        "$res = Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult]); "
        "$res.Lines | ForEach-Object { $_.Text }"
    )
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=15)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return ""


def _extract_text_from_image(data: bytes) -> str:
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception as e:
        raise HTTPException(422, f"Invalid image file: {e}")

    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        img.save(tmp, "PNG")
        txt = _ocr_windows(tmp)
        return txt
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _parse_lines_to_rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if "|" in line:
            parts = [p.strip() for p in line.split("|") if p.strip()]
        elif "\t" in line:
            parts = [p.strip() for p in line.split("\t") if p.strip()]
        elif "," in line:
            parts = [p.strip() for p in line.split(",") if p.strip()]
        else:
            parts = [p.strip() for p in re.split(r"\s{2,}", line) if p.strip()]
        if parts:
            rows.append(parts)
    return rows


def _classify_sheet(headers: list[str], rows: list[list[str]]) -> str:
    joined = " ".join(h.lower() for h in headers)
    if any(k in joined for k in ("gstin", "credit_limit", "customer")):
        return "customers"
    if any(k in joined for k in ("vehicle", "tare", "capacity", "number")):
        return "vehicles"
    if any(k in joined for k in ("rate", "material_code", "20mm", "40mm")):
        return "rates"
    if any(k in joined for k in ("payment", "mode", "upi", "receipt", "amount")):
        return "payments"
    return "customers"


def _summarize(kind: str, rows: list[list[str]]) -> tuple[str, str]:
    n = max(0, len(rows) - 1)
    labels = {
        "customers": ("Customer Master Sheet", "வாடிக்கையாளர் பட்டியல்"),
        "vehicles": ("Vehicle Master Sheet", "வாகனப் பட்டியல்"),
        "rates": ("Material Rate Card Sheet", "பொருள் விலைப்பட்டியல்"),
        "payments": ("Customer Payment / Collection Sheet", "பணம் வசூல் பட்டியல்"),
    }
    en_name, ta_name = labels.get(kind, ("Excel Data Sheet", "எக்செல் தரவு"))
    en = f"This is a {en_name} with {n} data row(s). It has been automatically mapped and imported into your software."
    ta = f"இது {n} பதிவுகள் கொண்ட {ta_name} ஆகும். இதில் உள்ள தகவல்கள் தானாகவே மென்பொருளில் சேமிக்கப்பட்டுவிட்டன."
    return en, ta


def import_excel_image(ctx, image_bytes: bytes, kind_override: Optional[str] = None,
                       hint_text: Optional[str] = None) -> dict:
    raw_text = (hint_text or "").strip() or _extract_text_from_image(image_bytes)
    if not raw_text:
        raise HTTPException(
            422,
            "Could not read text from the image. Please upload a clearer, cropped screenshot of the Excel table.",
        )
    rows = _parse_lines_to_rows(raw_text)
    if len(rows) < 2:
        raise HTTPException(422, "Detected fewer than 2 rows (header + data) in the image.")

    headers = rows[0]
    kind = kind_override if kind_override in excel_store.TEMPLATES else _classify_sheet(headers, rows)
    en_sum, ta_sum = _summarize(kind, rows)

    # Build an .xlsx in memory and reuse excel_store.import_excel
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)

    res = excel_store.import_excel(ctx, kind, buf.getvalue())
    return {
        **res,
        "rows_detected": len(rows) - 1,
        "summary_en": en_sum,
        "summary_ta": ta_sum,
        "extracted_preview": rows[:5],
    }
