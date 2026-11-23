"""refit-calibration: refit Jev's calibration map on the words (J) placed, and match τ to it.

The shipped map (`fit.py`) was fit on the prototype's 724 Board-word pairs. On the words (J) actually
places it is over-confident in the middle (raw 0.7 maps to 0.59; those words Link about 24% of the
time). This refits the same isotonic map on placed words: each placed word's raw Jev p against each
Anchor word with no KB Pair Score, labelled by whether its Pair Score cleared the Link threshold.

Training Games: every Roster (J) Game outside Practice-eval (Practice-train, and Dailies with
`human_done`), so Practice-eval stays a held-out test. The refit lowers V everywhere, so it also
records `tau_matched`: the τ at which as many first batches clear it as clear τ = 0.25 with the
shipped map, on the same training turns. A Trial Agent uses both (`calibration` and `tau` settings).

    uv run refit-calibration    # writes data/calibration/<model>.placed.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from linxicon_agent.agent.prompts import board_state
from linxicon_agent.agent.value import LAMBDA, TAU, side_p, value
from linxicon_agent.analysis.games import load_games
from linxicon_agent.env.environment import Observation
from linxicon_agent.env.rules import LINK_THRESHOLD
from linxicon_agent.jev.calibration import CalibrationMap
from linxicon_agent.jev.client import MODEL
from linxicon_agent.jev.fit import DATA, isotonic, map_path
from linxicon_agent.runner.run_daily import DEFAULT_RUNS
from linxicon_agent.trace.trace import board_at, placements, read_trace

HELD_OUT = "practice-eval"


def placed_map_path(model: str = MODEL) -> Path:
    return DATA / f"{model.replace('/', '_')}.placed.json"


def training_traces(runs: Path) -> list[Path]:
    """Every Roster (J) Game's Trace outside Practice-eval."""
    return [runs / g.id for g in load_games(runs) if g.generator == "J" and g.group != HELD_OUT]


def turns(events: list[dict[str, Any]]) -> Iterator[tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]]:
    """Each (J) turn that placed a word: the turn, its Board state (Sides) and its Placement."""
    start = next(e for e in events if e["event"] == "game_start")
    placed = {e["n"]: e for e in events if e["event"] == "placement"}
    history = placements(events)
    for t in (e for e in events if e["event"] == "turn" and e.get("selected")):
        n = t["n"]
        board, links = board_at(events, n - 1)
        obs = Observation(start["tl"], start["br"], board, links, tuple(history[:n - 1]), n - 1,
                          start["budget"] - n + 1, "in_progress", None)
        yield t, board_state(obs), placed.get(n)


def points(events: list[dict[str, Any]]) -> list[tuple[float, bool]]:
    """(raw p, Linked) for each placed word and Anchor word that had no known KB Pair Score."""
    out = []
    for t, _, placement in turns(events):
        if placement is None or placement["outcome"] == "refused" or placement["word"] != t["selected"]:
            continue
        c = next((c for c in t["candidates"] if c["word"] == t["selected"] and "p_raw" in c), None)
        if c is None:
            continue
        scores = dict(map(tuple, placement["scores"]))
        for w in (t["anchor"]["start"], t["anchor"]["target"]):
            if w in scores and w in c["p_raw"] and w not in (c.get("p_kb") or {}):
                out.append((c["p_raw"][w], scores[w] >= LINK_THRESHOLD))
    return out


def rescore(turn: dict[str, Any], state: dict[str, Any], calibration: Callable[[float], float],
            lam: float = LAMBDA) -> list[tuple[str, int, float]]:
    """(word, batch, V) for each scored Candidate of a (J) turn, its raw p put through `calibration`."""
    out = []
    for c in turn["candidates"]:
        if "V" not in c:
            continue
        p = {w: float(c["p_kb"][w] >= LINK_THRESHOLD) if w in (c.get("p_kb") or {}) else calibration(c["p_raw"][w])
             for w in c["p"]}
        ps, ms = side_p(p, state["start_side"])
        pt, mt = side_p(p, state["target_side"])
        out.append((c["word"], c["batch"], value(ps, pt, ms, mt, lam)))
    return out


def first_batch_best(scored: list[tuple[str, int, float]]) -> float:
    first = min(b for _, b, _ in scored)
    return max(v for _, b, v in scored if b == first)


def matched_tau(traces: list[Path], current: CalibrationMap, refit: CalibrationMap) -> tuple[float, float]:
    """The τ under `refit` that as many first batches clear as clear TAU under `current`, and that share."""
    cur, new = [], []
    for path in traces:
        for t, state, _ in turns(read_trace(path)):
            if scored := rescore(t, state, current):
                cur.append(first_batch_best(scored))
                new.append(first_batch_best(rescore(t, state, refit)))
    share = sum(v >= TAU for v in cur) / len(cur)
    new.sort()
    return new[min(int((1 - share) * len(new)), len(new) - 1)], share


def fit_placed(runs: Path, model: str = MODEL) -> dict[str, Any]:
    traces = training_traces(runs)
    pts = [p for path in traces for p in points(read_trace(path))]
    x, y = isotonic([(p, float(linked)) for p, linked in pts])
    refit = CalibrationMap(model, tuple(x), tuple(y), "")
    tau, share = matched_tau(traces, CalibrationMap.load(map_path(model)), refit)
    ids = sorted(str(p.relative_to(runs)) for p in traces)
    return {"model": model, "pairs": len(pts), "links": sum(linked for _, linked in pts),
            "threshold": LINK_THRESHOLD, "fit_on": "placed words, Roster (J) Games outside Practice-eval",
            "games": len(ids), "source_sha256": hashlib.sha256("\n".join(ids).encode()).hexdigest(),
            "tau_matched": round(tau, 4), "first_batches_clearing": round(share, 4),
            "x": [round(v, 6) for v in x], "y": [round(v, 6) for v in y]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--out", type=Path, help="default: data/calibration/<model>.placed.json")
    args = parser.parse_args(argv)
    result = fit_placed(args.runs, args.model)
    out = args.out or placed_map_path(args.model)
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(f"{out}: {result['games']} Games, {result['pairs']} pairs, {result['links']} Links, {len(result['x'])} steps, "
          f"tau_matched {result['tau_matched']} (first batches clearing: {result['first_batches_clearing']}), "
          f"sha256 {hashlib.sha256(out.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
