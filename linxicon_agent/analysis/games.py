"""Scored Games: one record per (Player, Game) Trace under a runs directory (spec §7)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from linxicon_agent.env.rules import LINK_THRESHOLD
from linxicon_agent.trace.trace import daily_hidden, daily_id, read_trace, stopped

KB_CONDITIONS = {"off": "off", "daily": "Daily-learned", "practice": "Practice-frozen",
                 "practice-daily": "Practice + Daily"}  # a KB Player is named <generator>-<condition>


@dataclass(frozen=True)
class GameRecord:
    id: str  # the Trace's path under the runs directory
    player: str
    group: str  # "daily", or the Pair Set ("practice-eval", "practice-train", ...)
    unit: int | str | tuple[str, str]  # what pairs Games across Players: the Daily's id, the pair's number in
    # its Set, or for a random Practice pair the pair itself
    pair: tuple[str, str]
    outcome: str  # won | budget-lost | game-cap-lost | stopped
    placements: int
    chain: int | None  # Chain length (words, both ends included), solved Games only
    llm_usd: float
    jev_usd: float
    seconds: float
    budget: int = 48  # the Game's Placement Budget
    trial: bool = False
    audit: bool = False
    turns: int = 0  # agent turns (a human has none)
    llm_seconds: float = 0.0  # LLM latency summed over the turns
    candidates: int = 0  # Candidates proposed, before filtering
    filtered: Counter[str] = field(default_factory=Counter)  # Candidates filtered out, by reason
    kb: bool = False  # whether the Player read a Knowledge Base
    hinted: tuple[tuple[str | None, str], ...] = ()  # KB Players: (hint kind or None, outcome) per Placement
    generator: str | None = None  # the agent's generator: a, b, c or J (None for the human)
    forecasts: tuple[tuple[float, bool], ...] = ()  # (c) and (J): (forecast, linked) per placed word and Anchor word

    @property
    def solved(self) -> bool:
        return self.outcome == "won"

    @property
    def placements_or_budget(self) -> int:
        """Placements, with an unsolved Game counted at its full Placement Budget."""
        return self.placements if self.solved else self.budget


def load_games(runs: Path, *, include_trials: bool = False) -> list[GameRecord]:
    """Every scored Game under `runs`. Dry runs never count; trial (and audit) Games only with
    `include_trials`. A Daily agent's Game stays hidden until that Daily's `human_done` marker
    exists, by the viewer's rule. A Game counts once it ends, either with `game_end` or stopped by
    `CandidateExhausted` (unsolved); one cut short by an infrastructure incident doesn't."""
    games = []
    for path in sorted(runs.rglob("trace.jsonl")):
        relative = path.relative_to(runs)
        events = read_trace(path)
        if relative.parts[0] == "dry-run" or not events or daily_hidden(runs, relative, events[0]):
            continue
        record = _record(relative.as_posix(), events, daily_id(relative, events[0]))
        if record and (include_trials or not record.trial):
            games.append(record)
    return games


def _record(trace_id: str, events: list[dict[str, Any]], day: str | None) -> GameRecord | None:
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
    placed = {e["n"]: e for e in events if e["event"] == "placement" and e["outcome"] != "refused"}
    return GameRecord(
        id=trace_id, player=start["player"], group=start.get("pair_set", start["game"]["type"]),
        unit=day or start.get("pair_n") or (start["tl"], start["br"]), pair=(start["tl"], start["br"]), outcome=outcome,
        placements=used, chain=len(end["chain"]) if outcome == "won" else None,
        llm_usd=sum((t.get("llm") or {}).get("cost_usd", 0) for t in turns),
        jev_usd=sum((t.get("jev") or {}).get("cost_usd", 0) for t in turns),
        seconds=(datetime.fromisoformat(end["at"]) - datetime.fromisoformat(start["at"])).total_seconds(),
        budget=start["budget"],
        trial=bool(start.get("trial")), audit=bool(start.get("audit")),
        turns=len(turns), llm_seconds=sum((t.get("llm") or {}).get("latency_ms", 0) for t in turns) / 1000,
        candidates=len(candidates), filtered=Counter(c["filter_reason"] for c in candidates if c.get("filter_reason")),
        kb=kb, hinted=tuple((hint.get(e["n"]), e["outcome"]) for e in events if e["event"] == "placement")
        if kb else (), generator=turns[0].get("generator") if turns else None,
        forecasts=tuple(f for t in turns if t["n"] in placed for f in _forecasts(t, placed[t["n"]])))


def _forecasts(turn: dict[str, Any], placement: dict[str, Any]) -> list[tuple[float, bool]]:
    """What the turn forecast for the placed word's Links to the two Anchor words, against whether each Link
    formed: (c)'s self-reported p_start/p_target, (J)'s calibrated Jev p. A known Pair Score from the KB is
    not a forecast, and neither are generators (a) and (b), which make none."""
    selected = next((c for c in turn.get("candidates") or [] if c["word"] == placement["word"]), None)
    anchor = turn.get("anchor") or {}
    if not selected or placement["word"] != turn.get("selected"):
        return []
    scores = {w: s for w, s in placement["scores"]}
    out = []
    for side, key in (("start", "p_start"), ("target", "p_target")):
        word = anchor.get(side)
        if word not in scores or word in (selected.get("p_kb") or {}):
            continue
        forecast = selected[key] if key in selected else (selected.get("p") or {}).get(word)
        if forecast is not None:
            out.append((forecast, scores[word] >= LINK_THRESHOLD))
    return out
