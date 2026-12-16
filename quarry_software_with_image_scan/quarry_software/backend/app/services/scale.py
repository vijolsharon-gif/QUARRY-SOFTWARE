"""Weight indicator access: serial reader with per-model parsers, plus a simulator."""
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from ..config import settings


class ScaleError(Exception):
    pass


@dataclass
class Reading:
    weight: int          # kg
    stable: bool
    raw: str = ""
    ts: float = field(default_factory=time.time)


# ---- parsers: line -> (kg, stable) | None -------------------------------------------------
def _to_kg(num: str, unit: str | None) -> int:
    v = float(num)
    return int(round(v * 1000)) if unit and unit.lower().startswith("t") else int(round(v))


def parse_generic(line: str):
    """Any line containing a number, e.g. '  12340 kg', 'ST 12340', 'W+012340'.
    Treated unstable if it contains US / M / '?'."""
    m = re.search(r"([-+]?\d+(?:\.\d+)?)\s*(kg|t)?", line, re.I)
    if not m:
        return None
    unstable = bool(re.search(r"\b(US|MOTION)\b|\?", line, re.I))
    return _to_kg(m.group(1), m.group(2)), not unstable


def parse_essae(line: str):
    """Essae style: 'ST,GS,+  12340 kg' / 'US,GS,+  12340 kg'."""
    m = re.match(r"\s*(ST|US)\s*,\s*\w+\s*,\s*([-+]?)\s*(\d+(?:\.\d+)?)\s*(kg|t)?", line, re.I)
    if not m:
        return None
    kg = _to_kg(m.group(3), m.group(4))
    return (-kg if m.group(2) == "-" else kg), m.group(1).upper() == "ST"


def parse_toledo(line: str):
    """Toledo continuous: STX, sign/status char(s), 6-digit weight ... e.g. '\\x02 0123400 ...'."""
    m = re.search(r"([?\s])\s*(\d{6})", line)
    if not m:
        return None
    return int(m.group(2)), m.group(1) != "?"


PARSERS = {"generic": parse_generic, "essae": parse_essae, "toledo": parse_toledo}


class SimulatorScale:
    def __init__(self):
        self.weight = 0
        self.stable = True
        self._lock = threading.Lock()

    def set(self, weight: int, stable: bool = True):
        with self._lock:
            self.weight, self.stable = int(weight), stable

    def read(self) -> Reading:
        with self._lock:
            return Reading(self.weight, self.stable, f"SIM {self.weight} kg")


class SerialScale:
    def __init__(self, port, baud, parser):
        import serial  # imported lazily so the app runs without hardware libs
        self._parse = PARSERS.get(parser, parse_generic)
        self._ser = serial.Serial(port, baud, timeout=1)
        self._last: Reading | None = None
        threading.Thread(target=self._loop, daemon=True, name="scale-reader").start()

    def _loop(self):
        while True:
            try:
                line = self._ser.readline().decode("ascii", "ignore").strip()
                if line and (p := self._parse(line)):
                    self._last = Reading(p[0], p[1], line)
            except Exception:
                time.sleep(0.5)

    def read(self) -> Reading:
        if not self._last or time.time() - self._last.ts > 3:
            raise ScaleError("No data from weight indicator (check cable/COM port/baud rate)")
        return self._last


_scale = None


def get_scale():
    global _scale
    if _scale is None:
        if settings.scale_mode == "serial":
            _scale = SerialScale(settings.scale_port, settings.scale_baud, settings.scale_parser)
        else:
            _scale = SimulatorScale()
    return _scale


def reset_scale():
    global _scale
    _scale = None


def capture_stable(min_weight: int = 0) -> Reading:
    """Wait for N consecutive stable, identical-within-tolerance readings."""
    need, tol = settings.scale_stable_reads, 10
    hist: deque[int] = deque(maxlen=need)
    deadline = time.time() + settings.scale_timeout_s
    scale = get_scale()
    while time.time() < deadline:
        r = scale.read()
        if r.stable:
            hist.append(r.weight)
            if len(hist) == need and max(hist) - min(hist) <= tol:
                if r.weight < min_weight:
                    raise ScaleError(f"Weight {r.weight} kg is below the minimum {min_weight} kg")
                return r
        else:
            hist.clear()
        time.sleep(0.15 if settings.scale_mode == "serial" else 0.01)
    raise ScaleError("Weight not stable - wait for the indicator to settle and retry")
