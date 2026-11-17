"""The spend ledger and the spend guard (spec §8).

The ledger is one JSONL file, one line per OpenRouter call, tagged with its run
and Player. The guard stops a run before a call could take the ledger's total
past the cap: each call reserves `reserve_usd` (the most one call is expected
to cost) until its real cost is known, so Players in parallel can't race past
the cap together.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class SpendCapReached(RuntimeError):
    pass


class SpendGuard:
    def __init__(self, ledger: Path, *, cap_usd: float, reserve_usd: float) -> None:
        self.ledger, self.cap_usd, self.reserve_usd = ledger, cap_usd, reserve_usd
        self._lock = threading.Lock()
        self._spent = spent(ledger)
        self._reserved = 0.0

    def before_call(self) -> None:
        with self._lock:
            if self._spent + self._reserved + self.reserve_usd > self.cap_usd:
                raise SpendCapReached(f"spend cap ${self.cap_usd} reached: ${self._spent:.4f} spent")
            self._reserved += self.reserve_usd

    def record(self, usage: dict[str, Any], **tags: Any) -> None:
        """Settle one call: its reservation is released and its real cost written to the ledger."""
        line = {"at": datetime.now(UTC).isoformat(timespec="milliseconds"), **tags, **usage}
        with self._lock:
            self._reserved = max(0.0, self._reserved - self.reserve_usd)
            self._spent += usage["cost_usd"]
            self.ledger.parent.mkdir(parents=True, exist_ok=True)
            with self.ledger.open("a") as f:
                f.write(json.dumps(line) + "\n")


def spent(ledger: Path) -> float:
    """The total cost the ledger records."""
    if not ledger.exists():
        return 0.0
    return sum(json.loads(line)["cost_usd"] for line in ledger.read_text().splitlines() if line)
