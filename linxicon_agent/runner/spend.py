"""The spend ledger and the spend guard (spec §8).

The ledger is one JSONL file, one line per OpenRouter call, tagged with its run
and Player. The guard stops a run before a call could take the ledger's total
past the cap: each call reserves `reserve_usd` (the most one call is expected
to cost) until its real cost is known, so Players in parallel can't race past
the cap together. Trials (and audits) have their own cap: a trial guard counts
and writes only lines tagged `trial`, a Roster guard only the others.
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
    def __init__(self, ledger: Path, *, cap_usd: float, reserve_usd: float, trial: bool = False) -> None:
        self.ledger, self.cap_usd, self.reserve_usd, self.trial = ledger, cap_usd, reserve_usd, trial
        self._lock = threading.Lock()
        self._spent = spent(ledger, trial=trial)
        self._reserved = 0.0

    def before_call(self) -> None:
        with self._lock:
            if self._spent + self._reserved + self.reserve_usd > self.cap_usd:
                raise SpendCapReached(f"spend cap ${self.cap_usd} reached: ${self._spent:.4f} spent")
            self._reserved += self.reserve_usd

    def record(self, usage: dict[str, Any], **tags: Any) -> None:
        """Settle one call: its reservation is released and its real cost written to the ledger."""
        line = {"at": datetime.now(UTC).isoformat(timespec="milliseconds"), **tags, **usage}
        if self.trial:
            line["trial"] = True
        with self._lock:
            self._reserved = max(0.0, self._reserved - self.reserve_usd)
            self._spent += usage["cost_usd"]
            self.ledger.parent.mkdir(parents=True, exist_ok=True)
            with self.ledger.open("a") as f:
                f.write(json.dumps(line) + "\n")


def spent(ledger: Path, *, trial: bool = False) -> float:
    """The total cost the ledger records for trials, or for everything else."""
    if not ledger.exists():
        return 0.0
    lines = [json.loads(line) for line in ledger.read_text().splitlines() if line]
    return sum(x["cost_usd"] for x in lines if x.get("trial", False) == trial)
