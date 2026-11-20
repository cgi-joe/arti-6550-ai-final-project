"""CLI relay: a human plays a Linxicon Game through the same Environment as the agents.

The human sees only the Observation (the Board by Side, its Links, each
Placement's scores) and, if enabled, a screenshot of the game's own page after
each Placement. Each Game is a directory holding its cookie jar, Trace,
manifest and screenshots; if the relay stops mid-game, running it again on the
same Game resumes from the jar and the Trace.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

import httpx

from linxicon_agent.adapter.client import LinxiconClient, LinxiconError
from linxicon_agent.env.environment import (
    Environment,
    Game,
    GameOver,
    LinxiconEnvironment,
    Observation,
    Placement,
    PlacementResult,
)
from linxicon_agent.env.rules import Link
from linxicon_agent.runner import record_daily
from linxicon_agent.trace.trace import (
    TraceWriter,
    placements,
    read_trace,
    write_manifest,
)

DEFAULT_RUNS = Path("runs")


def play(env: Environment, game: Game, trace: TraceWriter, read_word: Callable[[Observation], str | None],
         show: Callable[[str], None], *, history: Sequence[Placement] | None = None,
         on_placement: Callable[[PlacementResult], None] | None = None) -> Observation:
    """Play `game` until it ends or `read_word` returns None (the human left).

    With `history` (the Trace's Placements so far), the game is resumed rather
    than started. A game left mid-way gets no `game_end` line, so it can be
    resumed later.
    """
    obs = begin(env, game, trace, show, history=history)
    show(describe(obs))
    while obs.status == "in_progress":
        word = read_word(obs)
        if word is None:
            show("left mid-game; run the relay again to resume")
            return obs
        if not word.strip():
            continue
        try:
            r = env.place(word)
        except GameOver:
            break
        trace.placement(r)
        obs = r.observation
        show(describe_placement(r))
        show(describe(obs))
        if on_placement:
            on_placement(r)
    trace.game_end(obs)
    show(f"game over: {obs.status}" + (f" in {obs.placements_used} Placements" if obs.status == "won" else ""))
    return obs


def begin(env: Environment, game: Game, trace: TraceWriter, show: Callable[[str], None], *,
          history: Sequence[Placement] | None = None) -> Observation:
    """Start `game`, or resume it from `history` (its Trace's Placements), and write that to the Trace."""
    if history is None:
        obs = env.start(game)
        trace.game_start(obs)
        return obs
    obs, recovered = env.resume(game, history)
    trace.incident("resumed", placements=len(history))
    for r in recovered:
        trace.incident("recovered", word=r.placement.word, n=r.placement.n,
                       note="on the game's page but not in the Trace; scores are its drawn Links only")
        trace.placement(r)
        show(f"recovered from the game's page: {r.placement.word!r}")
    return obs


class Finished(Exception):
    """The Player has already finished this Game: one attempt per Player per Daily."""


def open_game(game_dir: Path, *, player: str, game: Game, resuming: bool = False) -> list[Placement] | None:
    """Ready `game_dir` for a human's Game: the Trace's Placements to resume from, or None to start.

    Writes the manifest on first use. Raises `Finished` if the Trace has a
    `game_end`, and FileNotFoundError if `resuming` but there is no Trace.
    """
    trace_path = game_dir / "trace.jsonl"
    history = None
    if trace_path.exists():
        events = read_trace(trace_path)
        if any(e["event"] == "game_end" for e in events):
            raise Finished(f"{player} has already finished this Game ({trace_path})")
        if any(e["event"] == "game_start" for e in events):
            history = placements(events)
    elif resuming:
        raise FileNotFoundError(f"no Trace at {trace_path}")
    if not (game_dir / "manifest.json").exists():
        write_manifest(game_dir, player=player, game_type=game.type, relay=True)
    return history


def todays_daily(runs: Path, player: str) -> tuple[record_daily.DailyPair, Path]:
    """Read and record today's Daily pair; returns it with the Player's Game directory."""
    with httpx.Client(timeout=30, follow_redirects=True) as http:
        pair = record_daily.fetch_daily_pair(http)
    record_daily.record(pair, record_daily.DEFAULT_RECORD_FILE)
    return pair, runs / "daily" / str(pair.game_id) / player


def describe_placement(r: PlacementResult) -> str:
    p = r.placement
    if p.outcome == "refused":
        return f"#{p.n} {p.word}: Refused ({p.reason})"
    scores = ", ".join(f"{w} {s:.3f}" for w, s in sorted(p.scores, key=lambda x: -x[1]))
    lines = [f"#{p.n} {p.word}: {p.outcome.capitalize()}", f"  scores: {scores}"]
    if r.evicted:
        lines.append("  removed Links: " + ", ".join(_link(x) for x in r.evicted))
    return "\n".join(lines)


def describe(obs: Observation) -> str:
    """The Board by Side, as text."""
    start, target = _side(obs.links, obs.tl), _side(obs.links, obs.br)
    floating = [w for w in obs.board if w not in start and w not in target]
    lines = [f"── {obs.tl} → {obs.br} · {obs.placements_used} used, {obs.placements_left} left · {obs.status}"]
    if obs.chain:
        lines.append("Chain: " + " – ".join(obs.chain))
    for name, side in [("Start Side", start), ("Target Side", target)]:
        if obs.chain and name == "Target Side":
            break
        words = [w for w in obs.board if w in side]
        lines.append(f"{name}: {', '.join(words)}")
        lines += [f"    {_link(x)}" for x in obs.links if x.a in side]
    lines.append(f"Floating: {', '.join(floating) or '-'}")
    return "\n".join(lines)


def _side(links: tuple[Link, ...], word: str) -> set[str]:
    side, grew = {word}, True
    while grew:
        grew = False
        for x in links:
            if (x.a in side) != (x.b in side):
                side |= {x.a, x.b}
                grew = True
    return side


def _link(x: Link) -> str:
    return f"{x.a} – {x.b} {x.score:.3f}"


# --- command line -------------------------------------------------------------


def _read_word(obs: Observation) -> str | None:
    try:
        return input(f"[{obs.placements_used + 1}/{obs.placements_used + obs.placements_left}] word> ")
    except (EOFError, KeyboardInterrupt):
        print()
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--practice", action="store_true", help="play a Practice Game instead of today's Daily")
    parser.add_argument("--resume", type=Path, metavar="GAME_DIR",
                        help="resume a Practice Game left mid-way (a Daily resumes on its own)")
    parser.add_argument("--player", default="human")
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS, help="where Game directories go (default: runs)")
    parser.add_argument("--no-screenshots", action="store_true", help="don't screenshot the game's page")
    args = parser.parse_args(argv)

    if args.resume:
        game, game_dir = Game("practice"), args.resume
    elif args.practice:
        game = Game("practice")
        game_dir = args.runs / "practice" / args.player / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    else:
        game = Game("daily")
        try:
            pair, game_dir = todays_daily(args.runs, args.player)
        except (record_daily.RecordError, httpx.HTTPError) as e:
            print(f"relay: could not read today's Daily: {e}", file=sys.stderr)
            return 1
        print(f"Daily #{pair.game_id} ({pair.date}): {pair.tl} → {pair.br}")

    trace_path = game_dir / "trace.jsonl"
    try:
        history = open_game(game_dir, player=args.player, game=game, resuming=bool(args.resume))
    except (Finished, FileNotFoundError) as e:
        print(f"relay: {e}", file=sys.stderr)
        return 1

    shots = None
    with LinxiconClient(game_dir / "jar.json") as client, \
            TraceWriter(trace_path, player=args.player, game=game) as trace:
        try:
            if not args.no_screenshots:
                from linxicon_agent.runner.screenshot import FINAL_SETTLE_S, SETTLE_S, Screenshots

                shots = Screenshots(game_dir / "jar.json", game.type, game_dir / "screenshots")

                def screenshot(r: PlacementResult) -> None:
                    settle = SETTLE_S if r.observation.status == "in_progress" else FINAL_SETTLE_S
                    print(f"  screenshot: {shots.take(r.placement.n, settle)}")
            env = LinxiconEnvironment(client)
            play(env, game, trace, _read_word, print, history=history,
                 on_placement=screenshot if shots else None)
        except (LinxiconError, httpx.HTTPError) as e:
            trace.incident(type(e).__name__, message=str(e))
            print(f"relay: {e}\nThe Game is saved in {game_dir}; run the relay again to resume.", file=sys.stderr)
            return 1
        finally:
            if shots:
                shots.close()
    print(f"Trace: {trace_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
