"""Traces: one JSONL file per (Player, Game) (spec §7).

Event lines, each with `event` and `at` (UTC): `game_start`, `turn` (whatever
the Player reports about its turn), `placement`, `incident`, `game_end`. A
`placement` line carries the Links it added and evicted, so the Board after
any Placement can be rebuilt from the Trace alone (`board_at`).
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

from linxicon_agent.env.environment import Game, Observation, Placement, PlacementResult
from linxicon_agent.env.rules import Link


def _links(links: tuple[Link, ...]) -> list[list[Any]]:
    return [[x.a, x.b, x.score] for x in links]


class TraceWriter:
    def __init__(self, path: Path, *, player: str, game: Game, **tags: Any) -> None:
        """`tags` (e.g. `trial=True`) go on the `game_start` line."""
        self.player, self.game, self.tags = player, game, tags
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file: IO[str] = path.open("a")

    def __enter__(self) -> TraceWriter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.file.close()

    def write(self, event: str, **data: Any) -> None:
        line = {"event": event, "at": datetime.now(UTC).isoformat(timespec="milliseconds"), **data}
        self.file.write(json.dumps(line) + "\n")
        self.file.flush()  # a crash loses nothing already written

    def game_start(self, obs: Observation) -> None:
        self.write("game_start", player=self.player, game=asdict(self.game), tl=obs.tl, br=obs.br,
                   budget=obs.placements_left, **self.tags)

    def turn(self, **data: Any) -> None:
        self.write("turn", **data)

    def placement(self, r: PlacementResult) -> None:
        p, obs = r.placement, r.observation
        self.write("placement", n=p.n, word=p.word, outcome=p.outcome, reason=p.reason,
                   scores=[list(x) for x in p.scores], added=_links(r.added), evicted=_links(r.evicted),
                   status=obs.status, placements_used=obs.placements_used)

    def incident(self, error: str, **data: Any) -> None:
        self.write("incident", error=error, **data)

    def game_end(self, obs: Observation) -> None:
        self.write("game_end", status=obs.status, chain=list(obs.chain) if obs.chain else None,
                   placements_used=obs.placements_used, board_words=len(obs.board))


def read_trace(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def stopped(events: list[dict[str, Any]]) -> bool:
    """Whether the Game ended in `CandidateExhausted`: an outcome (unsolved), not an infrastructure stop (spec §7)."""
    return bool(events) and events[-1]["event"] == "incident" and events[-1].get("error_type") == "CandidateExhausted"


def daily_id(relative: Path, start: dict[str, Any]) -> str | None:
    """The Daily a Daily Game played: from its path (`daily/<id>/<player>/`) or, for a trial, its `daily` tag."""
    if start["game"]["type"] != "daily":
        return None
    if relative.parts[0] == "daily" and len(relative.parts) == 4:
        return relative.parts[1]
    return str(start["daily"]) if start.get("daily") is not None else None


def daily_hidden(runs: Path, relative: Path, start: dict[str, Any]) -> bool:
    """Whether a Trace at `runs/relative` is an agent's Daily Game still hidden: until that Daily's `human_done`
    marker exists (spec §7). The human's own Game and dry runs never are."""
    if start["game"]["type"] != "daily" or relative.parts[0] == "dry-run":
        return False
    if start["player"] == "human" and relative.parent.name == "human":
        return False
    day = daily_id(relative, start)
    return day is None or not (runs / "daily" / day / "human_done").is_file()


def placements(events: list[dict[str, Any]]) -> list[Placement]:
    """The Placements a Trace records, in order (what `resume` needs)."""
    return [Placement(e["n"], e["word"], e["outcome"], e["reason"], tuple((w, s) for w, s in e["scores"]))
            for e in events if e["event"] == "placement"]


def board_at(events: list[dict[str, Any]], n: int) -> tuple[tuple[str, ...], tuple[Link, ...]]:
    """The Board words and Links right after Placement `n` (0 = the start)."""
    start = next(e for e in events if e["event"] == "game_start")
    board = [start["tl"], start["br"]]
    links: list[Link] = []
    for e in events:
        if e["event"] != "placement" or e["n"] > n:
            continue
        if e["outcome"] != "refused":
            board.append(e["word"])
        evicted = {Link(*x) for x in e["evicted"]}
        links = [x for x in links if x not in evicted] + [Link(*x) for x in e["added"]]
    return tuple(board), tuple(links)


def write_manifest(run_dir: Path, **fields: Any) -> Path:
    """Write `run_dir/manifest.json`: the code's commit (and whether the tree
    had uncommitted changes), the start time, and the run's own `fields`."""

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()

    manifest = {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain")),
                "started_at": datetime.now(UTC).isoformat(timespec="seconds"), **fields}
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "manifest.json"
    path.write_text(json.dumps(manifest, indent=1))
    return path
