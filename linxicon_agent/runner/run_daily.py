"""run-daily: every agent Player in the Roster config plays today's Daily, in parallel.

Each Player gets its own Game directory (cookie jar, Trace, manifest) under
`runs/daily/<game id>/<player>/`, next to the human's from the relay. Requests
to linxicon.com share one rate across all Players. Every OpenRouter call goes
in `runs/ledger.jsonl`, and the spend guard stops the run before the ledger
passes the config's cap. Running again resumes unfinished Players and skips
finished ones. Results stay hidden until `--human-done` marks the day.

With `--dry-run` the Players play the FakeEnvironment instead, under
`runs/dry-run/<UTC date>/<player>/`; the LLM calls are real and go in the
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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from linxicon_agent.adapter.client import LinxiconClient
from linxicon_agent.agent.loop import Agent, play_game
from linxicon_agent.agent.openrouter import OpenRouterClient
from linxicon_agent.env.environment import (
    Environment,
    FakeEnvironment,
    Game,
    LinxiconEnvironment,
)
from linxicon_agent.runner import record_daily
from linxicon_agent.runner.rate_limit import RateLimiter
from linxicon_agent.runner.spend import SpendGuard
from linxicon_agent.trace.trace import (
    TraceWriter,
    placements,
    read_trace,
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

    @classmethod
    def load(cls, path: Path) -> Config:
        raw = tomllib.loads(path.read_text())
        return cls(raw["model"], raw["rate"], raw["spend"]["cap_usd"], raw["spend"]["reserve_usd"],
                   raw["players"])


def _fake(budget: int) -> Environment:
    """The dry run's Game: no Pair Scores, so nothing ever Links."""
    return FakeEnvironment(*DRY_RUN_PAIR, {}, budget=budget)


def main(argv: list[str] | None = None, *, openrouter_transport: httpx.BaseTransport | None = None,
         fake_env: Callable[[int], Environment] = _fake) -> int:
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

    game = Game("daily")
    if args.dry_run:
        day = datetime.now(UTC).date().isoformat()
        day_dir, run = args.runs / "dry-run" / day, f"dry-run-{day}"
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
    limiter = RateLimiter(config.rate)
    guard = SpendGuard(args.runs / "ledger.jsonl", cap_usd=config.cap_usd, reserve_usd=config.reserve_usd)

    def play(player: str) -> None:
        settings = config.players[player]
        game_dir = day_dir / player
        trace_path = game_dir / "trace.jsonl"
        history = None
        if trace_path.exists():
            events = read_trace(trace_path)
            if any(e["event"] == "game_end" for e in events):
                return
            if any(e["event"] == "game_start" for e in events):
                history = placements(events)
        if not (game_dir / "manifest.json").exists():
            write_manifest(game_dir, player=player, game_type=game.type, dry_run=args.dry_run, **settings)
        with ExitStack() as stack:
            llm = stack.enter_context(OpenRouterClient(
                model=config.model, transport=openrouter_transport, before_call=guard.before_call,
                on_usage=lambda usage: guard.record(usage, run=run, player=player)))
            trace = stack.enter_context(TraceWriter(trace_path, player=player, game=game))
            if args.dry_run:
                env = fake_env(args.budget or 48)
            else:
                client = stack.enter_context(LinxiconClient(game_dir / "jar.json", throttle=limiter.wait))
                env = LinxiconEnvironment(client)
            play_game(env, game, Agent(llm, generator=settings["generator"]), trace, history=history)

    failed = 0
    with ThreadPoolExecutor(max_workers=len(config.players)) as pool:
        futures = {p: pool.submit(play, p) for p in config.players}
        for player, future in futures.items():
            if error := future.exception():
                failed += 1
                print(f"run-daily: {player} stopped: {error}", file=sys.stderr)

    marker = day_dir / "human_done"
    if args.human_done:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    ends = {p: _game_end(day_dir / p / "trace.jsonl") for p in config.players}
    if marker.exists():
        for player, end in ends.items():
            print(f"{player}: " + ("unfinished" if end is None else end["status"]
                                   + f" in {end['placements_used']} Placements"))
    else:
        print(f"{sum(e is not None for e in ends.values())}/{len(ends)} Players finished "
              "(results hidden until --human-done)")
    return 1 if failed else 0


def _game_end(trace_path: Path) -> dict[str, Any] | None:
    if not trace_path.exists():
        return None
    return next((e for e in read_trace(trace_path) if e["event"] == "game_end"), None)


if __name__ == "__main__":
    sys.exit(main())
