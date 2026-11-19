"""run-eval: the Practice-eval Players play the Practice-eval Set, the held-out yardstick (spec §7).

The Practice-eval Players are the KB-off ladder, the Roster's `a`, `b`, `c-off`
and `J-off` with their Roster settings, and one Player per Warm-up Checkpoint
and generator, `c-cp<n>` and `J-cp<n>`. A Checkpoint Player plays with its
trainer's settings (`run_train.trainer_settings`) and a read-only view of
Checkpoint n, so it learns nothing as it plays. Every Player plays the set's
pairs in order, each on the pair's own cookie (see `pair_sets`), so all of them
take turns on each pair. A Checkpoint Player waits until its Checkpoint exists
(`run-train`), and plays from the first run after that.

Each Player lives in `runs/practice-eval/<player>/`: `manifest.json` and one
directory per pair (`01/trace.jsonl`, ...). Running again continues each Player
from its first unfinished pair. A Game stopped by `CandidateExhausted` counts as
played and unsolved, and is never played again. When every Player has finished
every pair, the run writes the closed marker `runs/practice-eval/closed`: the
Set is closed, run-eval refuses to play it again, and run-trial's `--audit-eval`
may play it. OpenRouter and Jev calls count against the Roster's spend cap.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from linxicon_agent.env.environment import Environment
from linxicon_agent.kb.store import KnowledgeBase
from linxicon_agent.runner import pair_sets, players
from linxicon_agent.runner.rate_limit import RateLimiter
from linxicon_agent.runner.run_daily import DEFAULT_CONFIG, DEFAULT_RUNS, Config
from linxicon_agent.runner.run_train import BUDGET, CHECKPOINTS, trainer_settings
from linxicon_agent.runner.spend import SpendGuard
from linxicon_agent.trace.trace import write_manifest

EVAL_SET = "practice-eval"
CLOSED = Path(EVAL_SET) / "closed"  # under the runs directory
LADDER = ("a", "b", "c-off", "J-off")  # the Roster's KB-off Players
CHECKPOINT_PLAYERS = {f"{g}-cp{n}": (g, n) for g in ("c", "J") for n in CHECKPOINTS}


def eval_players(config: Config) -> dict[str, dict[str, Any]]:
    """Every Practice-eval Player's settings; a Checkpoint Player's `kb` is `checkpoint:<n>`."""
    ladder = {}
    for name in LADDER:
        if name not in config.players:
            raise ValueError(f"the KB-off ladder needs Roster Player {name!r}")
        if config.players[name].get("kb", "none") != "none":
            raise ValueError(f"Roster Player {name!r} is on the KB-off ladder, so its kb must be none")
        ladder[name] = {**config.players[name], "kb": "none"}
    trainers = {g: trainer_settings(config, g) for g in ("c", "J")}
    return ladder | {name: {**trainers[g], "kb": f"checkpoint:{n}"} for name, (g, n) in CHECKPOINT_PLAYERS.items()}


def main(argv: list[str] | None = None, *, openrouter_transport: httpx.BaseTransport | None = None,
         jev_transport: httpx.BaseTransport | None = None,
         environment: Callable[[tuple[str, str], int], Environment] | None = None) -> int:
    """`environment` (tests): play it instead of linxicon.com, given the pair and the Placement Budget."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--players", help="only these Players, e.g. a,b,c-cp25 (default: all)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    args = parser.parse_args(argv)
    config = Config.load(args.config)
    try:
        if (args.runs / CLOSED).exists():
            raise ValueError(f"the Practice-eval Set is closed ({args.runs / CLOSED}): its runs are complete")
        pairs = pair_sets.load(args.runs, EVAL_SET)
        settings = eval_players(config)
        chosen = args.players.split(",") if args.players else list(settings)
        if unknown := [p for p in chosen if p not in settings]:
            raise ValueError(f"--players: no Practice-eval Player {', '.join(unknown)} "
                             f"(they are {', '.join(settings)})")
    except ValueError as e:
        parser.error(str(e))

    def checkpoint(player: str) -> Path | None:
        if player not in CHECKPOINT_PLAYERS:
            return None
        return players.checkpoint_path(args.runs, *CHECKPOINT_PLAYERS[player])

    waiting = [p for p in chosen if (path := checkpoint(p)) and not path.exists()]
    playing = [p for p in chosen if p not in waiting]
    limiter = RateLimiter(config.rate)
    guard = SpendGuard(args.runs / "ledger.jsonl", cap_usd=config.cap_usd, reserve_usd=config.reserve_usd)

    def play(player: str) -> None:
        player_dir, player_settings = args.runs / EVAL_SET / player, settings[player]
        agent_settings = {k: v for k, v in player_settings.items() if k != "kb"}
        if not (player_dir / "manifest.json").exists():
            write_manifest(player_dir, player=player, pair_set=EVAL_SET, budget=BUDGET, kb=player_settings["kb"],
                           **players.manifest_fields(agent_settings))
        path = checkpoint(player)
        kb = KnowledgeBase.open(path) if path else KnowledgeBase.off()
        with players.agent(agent_settings, model=config.model, guard=guard, kb=kb,
                           tags={"run": EVAL_SET, "player": player},
                           openrouter_transport=openrouter_transport, jev_transport=jev_transport) as agent:
            for pair in pairs:
                pair_sets.play(pair, player_dir / f"{pair.n:02d}", player=player, agent=agent, pair_set=EVAL_SET,
                               budget=BUDGET, throttle=limiter.wait, environment=environment)

    failed = 0
    with ThreadPoolExecutor(max_workers=max(1, len(playing))) as pool:
        futures = {p: pool.submit(play, p) for p in playing}
        for player, future in futures.items():
            if error := future.exception():
                failed += 1
                print(f"run-eval: {player} stopped: {error}", file=sys.stderr)

    for player in waiting:
        print(f"{player}: waiting for Warm-up Checkpoint {CHECKPOINT_PLAYERS[player][1]}")
    unfinished = {p: n for p in settings
                  if (n := sum(not pair_sets.finished(args.runs / EVAL_SET / p / f"{x.n:02d}" / "trace.jsonl")
                               for x in pairs))}
    if unfinished:
        print(f"{len(settings) - len(unfinished)}/{len(settings)} Practice-eval Players finished; unfinished: "
              + ", ".join(f"{p} ({n} pairs)" for p, n in unfinished.items()))
    else:
        closed = args.runs / CLOSED
        closed.write_text(json.dumps({"closed_at": datetime.now(UTC).isoformat(timespec="seconds"),
                                      "players": list(settings), "pairs": len(pairs)}) + "\n")
        print(f"all {len(settings)} Practice-eval Players finished: the Practice-eval Set is closed ({closed})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
