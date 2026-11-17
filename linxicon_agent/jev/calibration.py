"""Isotonic calibration map from raw Jev p to the observed Link rate (spec §4)."""

from __future__ import annotations

import bisect
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CalibrationMap:
    """Piecewise-linear through (x, y), flat outside; `sha256` identifies the map file."""

    model: str
    x: tuple[float, ...]
    y: tuple[float, ...]
    sha256: str

    @classmethod
    def load(cls, path: Path) -> CalibrationMap:
        raw = path.read_bytes()
        data = json.loads(raw)
        return cls(data["model"], tuple(data["x"]), tuple(data["y"]), hashlib.sha256(raw).hexdigest())

    def __call__(self, p: float) -> float:
        if p <= self.x[0]:
            return self.y[0]
        if p >= self.x[-1]:
            return self.y[-1]
        i = bisect.bisect_right(self.x, p)
        x0, x1, y0, y1 = self.x[i - 1], self.x[i], self.y[i - 1], self.y[i]
        return y0 + (y1 - y0) * (p - x0) / (x1 - x0)
