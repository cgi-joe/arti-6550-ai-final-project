"""run-daily: every agent Player in the Roster config plays today's Daily, in parallel.

Each Player gets its own Game directory (cookie jar, Trace, manifest) under
`runs/daily/<game id>/<player>/`, next to the human's from the relay. Requests
to linxicon.com share one rate across all Players. Every OpenRouter call goes
in `runs/ledger.jsonl`, and the spend guard stops the run before the ledger
passes the config's cap. Running again resumes unfinished Players and skips
finished ones. A Game stopped by `CandidateExhausted` is finished, unsolved
(spec §7): resuming it would be a second attempt. Results stay hidden until
`--human-done` marks the day.

A Player with a Knowledge Base (`kb` in its config, see `players.open_kb`) keeps
its own file in `runs/kb/<player>.jsonl`, and each completed Game is written to
it. The Daily on day d reads only Daily lines from before d. The Practice-KB
Players (`practice-frozen`, `practice-daily`) start from their generator's Warm-up
Checkpoint 25 (`run-train`); until it exists they wait, and play from the first
day it does.

With `--dry-run` the Players play the FakeEnvironment instead, under
`runs/dry-run/<UTC date>/<player>/`, with their Knowledge Bases in
`runs/dry-run/<UTC date>/kb/`; the LLM and Jev calls are real and go in the
ledger.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from linxicon_agent.adapter.client import LinxiconClient
from linxicon_agent.agent.loop import CandidateExhausted, play_game
from linxicon_agent.env.environment import (
    Environment,
    FakeEnvironment,
    Game,
    LinxiconEnvironment,
)
from linxicon_agent.runner import players, record_daily
from linxicon_agent.runner.rate_limit import RateLimiter
from linxicon_agent.runner.spend import SpendGuard
from linxicon_agent.trace.trace import (
    TraceWriter,
    placements,
    read_trace,
    stopped,
    write_manifest,
)

DEFAULT_RUNS = Path("runs")
DEFAULT_CONFIG = Path("config/roster.toml")
DRY_RUN_PAIR = ("weapon", "desire")


@dataclass(frozen=True)
class Config:
    model: str
    rate: float  # linxicon.com requests per second, all Players together
    cap_usd: float
    reserve_usd: float  # the most one OpenRouter call is expected to cost
    players: dict[str, dict[str, Any]]
    trial_cap_usd: float | None = None  # trials' and audits' own cap (run-trial)

    @classmethod
    def load(cls, path: Path) -> Config:
        raw = tomllib.loads(path.read_text())
        spend = raw["spend"]
        return cls(raw["model"], raw["rate"], spend["cap_usd"], spend["reserve_usd"], raw["players"],
                   spend.get("trial_cap_usd"))


def _fake(budget: int) -> Environment:
    """The dry run's Game: no Pair Scores, so nothing ever Links."""
    return FakeEnvironment(*DRY_RUN_PAIR, {}, budget=budget)


def main(argv: list[str] | None = None, *, openrouter_transport: httpx.BaseTransport | None = None,
         jev_transport: httpx.BaseTransport | None = None, fake_env: Callable[[int], Environment] = _fake) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    parser.add_argument("--dry-run", action="store_true", help="play the FakeEnvironment, not the Daily")
    parser.add_argument("--human-done", action="store_true",
                        help="the human has played this Daily: show the agents' results from now on")
    parser.add_argument("--budget", type=int, help="dry run only: a lower Placement Budget, for a cheap check")
    args = parser.parse_args(argv)
    if args.budget is not None and not args.dry_run:
        parser.error("--budget is for --dry-run only; the Daily's Placement Budget is 48")
    config = Config.load(args.config)
    if "human" in config.players:
        parser.error("'human' is the relay's Player; agent Players need other names")
    for player, settings in config.players.items():
        try:
            players.check(settings)
            if any(k in settings for k in players.LESSONS_SETTINGS):
                raise ValueError("Lessons are trial-only (run-trial --lessons)")
        except ValueError as e:
            parser.error(f"{player}: {e}")

    game = Game("daily")
    if args.dry_run:
        day = datetime.now(UTC).date()
        day_dir, run = args.runs / "dry-run" / day.isoformat(), f"dry-run-{day}"
        kb_dir = day_dir / "kb"
    else:
        try:
            with httpx.Client(timeout=30, follow_redirects=True) as http:
                pair = record_daily.fetch_daily_pair(http)
            record_daily.record(pair, record_daily.DEFAULT_RECORD_FILE)
        except (record_daily.RecordError, httpx.HTTPError) as e:
            print(f"run-daily: could not read today's Daily: {e}", file=sys.stderr)
            return 1
        print(f"Daily #{pair.game_id} ({pair.date})")
        day_dir, run = args.runs / "daily" / str(pair.game_id), f"daily-{pair.game_id}"
        day, kb_dir = date.fromisoformat(pair.date), args.runs / "kb"
    limiter = RateLimiter(config.rate)
    guard = SpendGuard(args.runs / "ledger.jsonl", cap_usd=config.cap_usd, reserve_usd=config.reserve_usd)

    def checkpoint(player: str) -> Path:
        return players.checkpoint_path(args.runs, config.players[player]["generator"])

    waiting = [p for p, s in config.players.items()
               if players.waits_for_checkpoint(s.get("kb", "none"), kb_dir / f"{p}.jsonl", checkpoint(p))]
    playing = [p for p in config.players if p not in waiting]

    def play(player: str) -> None:
        settings = config.players[player]
        game_dir = day_dir / player
        trace_path = game_dir / "trace.jsonl"
        kb = players.open_kb(settings.get("kb", "none"), kb_dir / f"{player}.jsonl", before=day,
                             checkpoint=checkpoint(player))
        history = None
        if trace_path.exists():
            events = read_trace(trace_path)
            if any(e["event"] == "game_end" for e in events) or stopped(events):
                if kb.writable:  # in case the last run stopped between the game_end and the write
                    kb.record_game(events, game_id=run, day=day)
                return
            if any(e["event"] == "game_start" for e in events):
                history = placements(events)
        if not (game_dir / "manifest.json").exists():
            write_manifest(game_dir, player=player, game_type=game.type, dry_run=args.dry_run,
                           **players.manifest_fields(settings))
        with ExitStack() as stack:
            agent = stack.enter_context(players.agent(
                settings, model=config.model, guard=guard, tags={"run": run, "player": player}, kb=kb,
                openrouter_transport=openrouter_transport, jev_transport=jev_transport))
            trace = stack.enter_context(TraceWriter(trace_path, player=player, game=game))
            if args.dry_run:
                env = fake_env(args.budget or 48)
            else:
                client = stack.enter_context(LinxiconClient(game_dir / "jar.json", throttle=limiter.wait))
                env = LinxiconEnvironment(client)
            try:
                play_game(env, game, agent, trace, history=history)
            except CandidateExhausted:
                pass  # an outcome, hidden like any other until --human-done
        if kb.writable:
            kb.record_game(read_trace(trace_path), game_id=run, day=day)

    failed = 0
    with ThreadPoolExecutor(max_workers=max(1, len(playing))) as pool:
        futures = {p: pool.submit(play, p) for p in playing}
        for player, future in futures.items():
            if error := future.exception():
                failed += 1
                print(f"run-daily: {player} stopped: {error}", file=sys.stderr)

    marker = day_dir / "human_done"
    if args.human_done:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    if waiting:
        print(f"{', '.join(waiting)}: waiting for Warm-up Checkpoint {players.PRACTICE_CHECKPOINT}")
    ends = {p: _game_end(day_dir / p / "trace.jsonl") for p in playing}
    if marker.exists():
        for player, end in ends.items():
            print(f"{player}: " + ("unfinished" if end is None else end["status"]
                                   + f" in {end['placements_used']} Placements"))
    else:
        print(f"{sum(e is not None for e in ends.values())}/{len(ends)} Players finished "
              "(results hidden until --human-done)")
    return 1 if failed else 0


def _game_end(trace_path: Path) -> dict[str, Any] | None:
    """The Game's end, a stop by `CandidateExhausted` included; None while unfinished."""
    if not trace_path.exists():
        return None
    events = read_trace(trace_path)
    if stopped(events):
        return {"status": "stopped (CandidateExhausted)",
                "placements_used": sum(e["event"] == "placement" for e in events)}
    return next((e for e in events if e["event"] == "game_end"), None)


if __name__ == "__main__":
    sys.exit(main())
