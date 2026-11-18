"""run-train: the Practice-KB trainers play the Practice-train Set with their KB on, taking Warm-up Checkpoints.

There is one trainer per generator, (c) and (J), named `train-c` and `train-J`.
Each plays with the settings of the Roster Players that use its Checkpoints
(`kb = "practice-frozen"` or `"practice-daily"`, see `players.open_kb`). A
trainer plays the set's pairs in order, each on the pair's own cookie (see
`pair_sets`), and writes each completed Game to its Knowledge Base. After
Game n, for each n in CHECKPOINTS, it freezes a copy of that KB as Warm-up
Checkpoint n. A Game stopped by `CandidateExhausted` counts as played and
unsolved (spec §7): it is written to the KB and never played again.

Each trainer lives in `runs/practice-train/<generator>/`: `manifest.json`,
`kb.jsonl`, one directory per pair (`001/trace.jsonl`, ...) and
`checkpoints/<n>.jsonl`. Running again continues from the first unfinished
pair. An unfinished Game is played again from a fresh retry of its pair: its
Trace is kept as `trace.stopped-<k>.jsonl` and it wrote nothing to the KB.
OpenRouter and Jev calls count against the Roster's spend cap.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from linxicon_agent.adapter.client import LinxiconClient
from linxicon_agent.agent.loop import CandidateExhausted, play_game
from linxicon_agent.env.environment import Environment, Game, LinxiconEnvironment
from linxicon_agent.kb.store import KnowledgeBase
from linxicon_agent.runner import pair_sets, players
from linxicon_agent.runner.rate_limit import RateLimiter
from linxicon_agent.runner.run_daily import DEFAULT_CONFIG, DEFAULT_RUNS, Config
from linxicon_agent.runner.spend import SpendGuard
from linxicon_agent.trace.trace import TraceWriter, read_trace, stopped, write_manifest

TRAIN_SET = "practice-train"
CHECKPOINTS = (5, 10, 20, 25, 50, 75, 100)
BUDGET = 48


def trainer_settings(config: Config, generator: str) -> dict[str, Any]:
    """The settings shared by the Roster Players that use this generator's Checkpoints."""
    practice_settings = [{k: v for k, v in s.items() if k != "kb"} for s in config.players.values()
             if s.get("kb") in players.PRACTICE_KB and s["generator"] == generator]
    if not practice_settings:
        raise ValueError(f"no Roster Player with generator {generator!r} uses the Practice-train Checkpoints")
    if any(s != practice_settings[0] for s in practice_settings):
        raise ValueError(f"the Roster's Practice-KB ({generator}) Players differ in settings: {practice_settings}")
    return practice_settings[0]


def _freeze(source: Path, to: Path) -> None:
    """Copy `source` to `to`, which appears whole or not at all."""
    to.parent.mkdir(parents=True, exist_ok=True)
    tmp = to.with_name(f".{to.name}.tmp")
    shutil.copyfile(source, tmp)
    tmp.rename(to)


def _finished(events: list[dict[str, Any]]) -> bool:
    return any(e["event"] == "game_end" for e in events) or stopped(events)


def main(argv: list[str] | None = None, *, openrouter_transport: httpx.BaseTransport | None = None,
         jev_transport: httpx.BaseTransport | None = None,
         environment: Callable[[tuple[str, str], int], Environment] | None = None) -> int:
    """`environment` (tests): play it instead of linxicon.com, given the pair and the Placement Budget."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--to", type=int, required=True, help="play pairs 1..N (e.g. 25 for Checkpoint 25)")
    parser.add_argument("--generators", default="c,J", help="which trainers: c, J or c,J (default)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    args = parser.parse_args(argv)
    config = Config.load(args.config)
    generators = args.generators.split(",")
    try:
        if unknown := set(generators) - {"c", "J"}:
            raise ValueError(f"--generators: only c and J train, not {', '.join(sorted(unknown))}")
        pairs = pair_sets.load(args.runs, TRAIN_SET)
        if not 1 <= args.to <= len(pairs):
            raise ValueError(f"--to must be 1..{len(pairs)}, the Practice-train Set's size")
        settings = {g: trainer_settings(config, g) for g in generators}
    except ValueError as e:
        parser.error(str(e))

    limiter = RateLimiter(config.rate)
    guard = SpendGuard(args.runs / "ledger.jsonl", cap_usd=config.cap_usd, reserve_usd=config.reserve_usd)

    def train(generator: str) -> None:
        name, train_dir = f"train-{generator}", args.runs / TRAIN_SET / generator
        if not (train_dir / "manifest.json").exists():
            write_manifest(train_dir, player=name, pair_set=TRAIN_SET, budget=BUDGET,
                           **players.manifest_fields(settings[generator]))
        kb = KnowledgeBase.open(train_dir / "kb.jsonl", writable=True)
        tags = {"run": TRAIN_SET, "player": name}
        with players.agent(settings[generator], model=config.model, guard=guard, tags=tags, kb=kb,
                           openrouter_transport=openrouter_transport, jev_transport=jev_transport) as agent:
            for pair in pairs[:args.to]:
                game_dir, game = train_dir / f"{pair.n:03d}", Game("practice", pair=(pair.tl, pair.br))
                trace_path = game_dir / "trace.jsonl"
                if not (trace_path.exists() and _finished(read_trace(trace_path))):
                    if trace_path.exists():
                        stopped = len(list(game_dir.glob("trace.stopped-*.jsonl"))) + 1
                        trace_path.rename(game_dir / f"trace.stopped-{stopped}.jsonl")
                    with ExitStack() as stack:
                        stack.enter_context(pair_sets.hold(pair))
                        trace = stack.enter_context(TraceWriter(trace_path, player=name, game=game,
                                                                pair_set=TRAIN_SET, pair_n=pair.n))
                        if environment:
                            env = environment((pair.tl, pair.br), BUDGET)
                        else:
                            client = stack.enter_context(LinxiconClient(pair.jar, throttle=limiter.wait))
                            env = LinxiconEnvironment(client, budget=BUDGET)
                        try:
                            play_game(env, game, agent, trace)
                        except CandidateExhausted:
                            print(f"{name}: pair {pair.n} stopped (CandidateExhausted): unsolved")
                # Also after a finished Game, in case the last run stopped before its KB write or Checkpoint.
                kb.record_game(read_trace(trace_path), game_id=f"{TRAIN_SET}/{generator}/{pair.n:03d}",
                               day=datetime.now(UTC).date())
                path = players.checkpoint_path(args.runs, generator, pair.n)
                if pair.n in CHECKPOINTS and not path.exists():
                    _freeze(kb.path, path)
                    print(f"{name}: Warm-up Checkpoint {pair.n}")

    failed = 0
    with ThreadPoolExecutor(max_workers=len(generators)) as pool:
        futures = {g: pool.submit(train, g) for g in generators}
        for generator, future in futures.items():
            if error := future.exception():
                failed += 1
                print(f"run-train: train-{generator} stopped: {error}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
