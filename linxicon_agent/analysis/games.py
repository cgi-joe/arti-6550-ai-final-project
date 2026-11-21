"""Scored Games: one record per (Player, Game) Trace under a runs directory (spec §7)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from linxicon_agent.trace.trace import read_trace, stopped

BUDGET = 48


@dataclass(frozen=True)
class GameRecord:
    id: str  # the Trace's path under the runs directory
    player: str
    group: str  # "daily", or the Pair Set ("practice-eval", "practice-train", ...)
    unit: int | str  # what pairs Games across Players: the Daily's id, or the pair's number in its Set
    pair: tuple[str, str]
    outcome: str  # won | budget-lost | game-cap-lost | stopped
    placements: int
    chain: int | None  # Chain length (words, both ends included), solved Games only
    llm_usd: float
    jev_usd: float
    seconds: float
    trial: bool = False
    audit: bool = False
    turns: int = 0  # agent turns (a human has none)
    llm_seconds: float = 0.0  # LLM latency summed over the turns
    candidates: int = 0  # Candidates proposed, before filtering
    filtered: Counter[str] = field(default_factory=Counter)  # Candidates filtered out, by reason
    kb: bool = False  # whether the Player read a Knowledge Base
    hinted: tuple[tuple[str | None, str], ...] = ()  # KB Players: (hint kind or None, outcome) per Placement

    @property
    def solved(self) -> bool:
        return self.outcome == "won"

    @property
    def placements_or_48(self) -> int:
        """Placements, with an unsolved Game counted at the full Placement Budget."""
        return self.placements if self.solved else BUDGET


def load_games(runs: Path, *, include_trials: bool = False) -> list[GameRecord]:
    """Every scored Game under `runs`. Dry runs never count; trial (and audit) Games only with
    `include_trials`. A Daily agent's Game stays hidden until that Daily's `human_done` marker
    exists, as in the viewer. A Game counts once it ends, either with `game_end` or stopped by
    `CandidateExhausted` (unsolved); one cut short by an infrastructure incident doesn't."""
    games = []
    for path in sorted(runs.rglob("trace.jsonl")):
        parts = path.relative_to(runs).parts
        if parts[0] == "dry-run":
            continue
        day = parts[1] if parts[0] == "daily" else None
        if day and parts[2] != "human" and not (runs / "daily" / day / "human_done").is_file():
            continue
        record = _record("/".join(parts), read_trace(path), day)
        if record and (include_trials or not record.trial):
            games.append(record)
    return games


def _record(trace_id: str, events: list[dict[str, Any]], day: str | None) -> GameRecord | None:
    if not events:
        return None
    start = events[0]
    end = next((e for e in events if e["event"] == "game_end"), None)
    if end:
        outcome, used = end["status"], end["placements_used"]
    elif stopped(events):
        end, outcome = events[-1], "stopped"
        used = max((e["placements_used"] for e in events if e["event"] == "placement"), default=0)
    else:
        return None
    turns = [e for e in events if e["event"] == "turn"]
    candidates = [c for t in turns for c in t.get("candidates") or []]
    kb = any(t.get("kb_hints") is not None for t in turns)
    hint = {t["n"]: t.get("kb_hint") for t in turns}
    return GameRecord(
        id=trace_id, player=start["player"], group=start.get("pair_set", start["game"]["type"]),
        unit=day or start.get("pair_n"), pair=(start["tl"], start["br"]), outcome=outcome,
        placements=used, chain=len(end["chain"]) if outcome == "won" else None,
        llm_usd=sum((t.get("llm") or {}).get("cost_usd", 0) for t in turns),
        jev_usd=sum((t.get("jev") or {}).get("cost_usd", 0) for t in turns),
        seconds=(datetime.fromisoformat(end["at"]) - datetime.fromisoformat(start["at"])).total_seconds(),
        trial=bool(start.get("trial")), audit=bool(start.get("audit")),
        turns=len(turns), llm_seconds=sum((t.get("llm") or {}).get("latency_ms", 0) for t in turns) / 1000,
        candidates=len(candidates), filtered=Counter(c["filter_reason"] for c in candidates if c.get("filter_reason")),
        kb=kb, hinted=tuple((hint.get(e["n"]), e["outcome"]) for e in events if e["event"] == "placement")
        if kb else ())
