"""record-pairs: record a pair set, Practice pairs any Player can replay later.

Linxicon replays a Practice pair only on the cookie that holds it (same-cookie
retry), so each pair keeps its own cookie. A set lives in
`runs/pairs/<name>/`: `pairs.jsonl` (one line per pair: `n`, `tl`, `br`,
`recorded_at`) and one directory per pair (`01/`, `02/`, ...) with its
`jar.json`. Recording places nothing. A set is fixed once recorded, and sets
are disjoint: a pair already in a recorded set or played by a trial (the Pilot's
fresh pairs, say), either way round, is redrawn.

Every Player plays pair n on that pair's cookie, so two runs can't play the
same pair at once: a Game holds the pair's lock while it plays (`hold`).
`play` is how a Roster run (run-train, run-eval) plays a pair once per Player.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from linxicon_agent.adapter.client import LinxiconClient, LinxiconError
from linxicon_agent.adapter.seroval import SerovalError
from linxicon_agent.agent.loop import Agent, CandidateExhausted, play_game
from linxicon_agent.env.environment import Environment, Game, LinxiconEnvironment
from linxicon_agent.runner.run_daily import DEFAULT_RUNS
from linxicon_agent.trace.trace import TraceWriter, read_trace, stopped

MAX_DRAWS = 5  # fresh cookies tried per pair before giving up on a pair no set has


@dataclass(frozen=True)
class SetPair:
    n: int  # 1-based, in recorded order
    tl: str
    br: str
    dir: Path  # holds the pair's cookie

    @property
    def jar(self) -> Path:
        return self.dir / "jar.json"


def _root(runs: Path, name: str) -> Path:
    # One spelling per set, so a name check (e.g. run-trial's Practice-eval refusal) can't be dodged with a path.
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise ValueError(f"a pair set's name is lowercase letters, digits and dashes, not {name!r}")
    return runs / "pairs" / name


def load(runs: Path, name: str) -> list[SetPair]:
    path = _root(runs, name) / "pairs.jsonl"
    if not path.exists():
        raise ValueError(f"no pair set {name!r} in {path.parent.parent} (record one with record-pairs)")
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    return [SetPair(x["n"], x["tl"], x["br"], path.parent / f"{x['n']:02d}") for x in lines]


def record(runs: Path, name: str, count: int, *,
           client: Callable[[Path], LinxiconClient] = LinxiconClient) -> list[SetPair]:
    """Start `count` fresh Practice rounds, each on a new cookie, and keep them as set `name`.
    The set appears only once every pair is recorded."""
    root = _root(runs, name)
    if root.exists():
        raise ValueError(f"pair set {name!r} is already recorded in {root}: a set is fixed once recorded")
    taken = {frozenset((p.tl, p.br)) for other in sorted(root.parent.glob("*/pairs.jsonl"))
             if not other.parent.name.startswith(".")  # another recording in progress
             for p in load(runs, other.parent.name)}
    taken |= {frozenset((e["tl"], e["br"])) for trace in sorted(runs.glob("trials/*/*/*/trace.jsonl"))
              for e in read_trace(trace)[:1] if e["event"] == "game_start"}
    tmp = root.with_name(f".{name}.recording-{os.getpid()}")
    try:
        lines = []
        for n in range(1, count + 1):
            for _ in range(MAX_DRAWS):
                shutil.rmtree(tmp / f"{n:02d}", ignore_errors=True)  # a redraw starts on a fresh cookie
                (tmp / f"{n:02d}").mkdir(parents=True)
                with client(tmp / f"{n:02d}" / "jar.json") as c:
                    obs = LinxiconEnvironment(c).start(Game("practice"))
                if frozenset((obs.tl, obs.br)) not in taken:
                    break
            else:
                raise ValueError(f"pair {n}: {MAX_DRAWS} draws in a row were already in a recorded set")
            taken.add(frozenset((obs.tl, obs.br)))
            lines.append({"n": n, "tl": obs.tl, "br": obs.br,
                          "recorded_at": datetime.now(UTC).isoformat(timespec="seconds")})
        (tmp / "pairs.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
        tmp.rename(root)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return load(runs, name)


@contextmanager
def hold(pair: SetPair) -> Iterator[None]:
    """Hold `pair`'s cookie for one Game, waiting while another run plays it."""
    with (pair.dir / "lock").open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"waiting for pair {pair.n:02d} ({pair.tl}/{pair.br}): another run is playing it", file=sys.stderr)
            fcntl.flock(f, fcntl.LOCK_EX)
        yield  # the lock goes with the file


def finished(trace_path: Path) -> bool:
    """Whether a Game is over: ended, or stopped by `CandidateExhausted` (played and unsolved, spec §7)."""
    if not trace_path.exists():
        return False
    events = read_trace(trace_path)
    return any(e["event"] == "game_end" for e in events) or stopped(events)


def play(pair: SetPair, game_dir: Path, *, player: str, agent: Agent, pair_set: str, budget: int,
         throttle: Callable[[], None], environment: Callable[[tuple[str, str], int], Environment] | None = None,
         ) -> None:
    """`player`'s Game on `pair`, in `game_dir/trace.jsonl`, unless it is already finished. An unfinished
    Game is played again from a fresh retry of the pair; its Trace is kept as `trace.stopped-<k>.jsonl`.
    `environment` (tests): play it instead of linxicon.com, given the pair and the Placement Budget."""
    trace_path, game = game_dir / "trace.jsonl", Game("practice", pair=(pair.tl, pair.br))
    if finished(trace_path):
        return
    if trace_path.exists():
        k = len(list(game_dir.glob("trace.stopped-*.jsonl"))) + 1
        trace_path.rename(game_dir / f"trace.stopped-{k}.jsonl")
    with ExitStack() as stack:
        stack.enter_context(hold(pair))
        trace = stack.enter_context(TraceWriter(trace_path, player=player, game=game,
                                                pair_set=pair_set, pair_n=pair.n))
        if environment:
            env = environment((pair.tl, pair.br), budget)
        else:
            env = LinxiconEnvironment(stack.enter_context(LinxiconClient(pair.jar, throttle=throttle)),
                                      budget=budget)
        try:
            play_game(env, game, agent, trace)
        except CandidateExhausted:
            print(f"{player}: pair {pair.n} stopped (CandidateExhausted): unsolved")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", required=True, dest="name", help="the set's name, e.g. pilot-repeat")
    parser.add_argument("--n", type=int, required=True, help="how many pairs")
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    args = parser.parse_args(argv)
    if args.n < 1:
        parser.error("--n must be at least 1")
    try:
        pairs = record(args.runs, args.name, args.n)
    except ValueError as e:
        parser.error(str(e))
    except (LinxiconError, SerovalError, httpx.HTTPError) as e:
        print(f"record-pairs: {e}", file=sys.stderr)
        return 1
    for p in pairs:
        print(f"{p.n:02d}  {p.tl} / {p.br}")
    print(f"recorded {len(pairs)} pairs in {_root(args.runs, args.name)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
