"""run-trial: a Trial Agent, any agent config outside the Roster, plays Practice Games.

The Trial Agent's TOML holds Player settings (see `players`), an optional
`name` (default: the file's stem) and an optional `fork = "<Roster Player>"`
to start from that Player's settings. Its Knowledge Base comes from `--kb`:
`none`, `ro:<path>` (read-only) or `fork:<path>` (a copy in the run directory,
written after each completed Game). Roster KB files are never opened writable.

Practice-eval pairs are refused: the Set is the held-out yardstick. Once
run-eval has closed it, `--audit-eval` may play them, as an audit.

Each run goes in `runs/trials/<name>/<UTC timestamp>/`: `manifest.json`,
`kb.jsonl` for a fork, `lessons.jsonl` for `--lessons learn`, and one
directory per Game (`trace.jsonl`, and `jar.json` unless the Game plays on a
pair set's cookie, see `pair_sets`).
The manifest, the Traces and the run's ledger lines carry `trial: true`, and
trial spend has its own cap.

Lessons (`kb.lessons`, docs/lessons-trial.md) come from `--lessons`: `none`,
`learn` (an empty book, and one writer call after each completed Game, its
book line in `lessons.jsonl`) or `ro:<path>[@n]` (the book a `learn` run held
after its Game n, default its last; frozen).
"""

from __future__ import annotations

import argparse
import itertools
import re
import sys
import tomllib
from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from linxicon_agent.adapter.client import LinxiconClient
from linxicon_agent.agent.loop import play_game
from linxicon_agent.agent.openrouter import OpenRouterClient, OpenRouterError
from linxicon_agent.env.environment import Environment, Game, LinxiconEnvironment
from linxicon_agent.kb.lessons import LessonBook, write_lessons
from linxicon_agent.runner import pair_sets, players, record_daily
from linxicon_agent.runner.run_daily import DEFAULT_CONFIG, DEFAULT_RUNS, Config
from linxicon_agent.runner.run_eval import CLOSED
from linxicon_agent.runner.spend import SpendCapReached, SpendGuard
from linxicon_agent.trace.trace import TraceWriter, read_trace, write_manifest

REGISTER_HEAD = """# Audit register

Trial runs played under an audit flag (spec §8). Analysis excludes them by default; the report lists every one.

| Date | Run | Flag | Config | Purpose |
|---|---|---|---|---|
"""


PRACTICE_EVAL_REFUSED = ("Practice-eval is held out: it is the yardstick, and its pairs replay on the Roster's "
                         "shared cookie")


def _games(spec: str, runs: Path, repeat: int, *,
           audit_eval: bool = False) -> list[tuple[Game, pair_sets.SetPair | None, dict[str, Any]]]:
    """Each Game to play, the set pair whose cookie it plays on (if any), and its Trace tags.
    `audit_eval`: Practice-eval pairs may play (the caller has checked that the Set is closed)."""
    kind, _, arg = spec.partition(":")
    on_eval = kind == "practice-eval" or spec == "set:practice-eval"
    if on_eval and not audit_eval:
        raise ValueError(PRACTICE_EVAL_REFUSED)
    if audit_eval and not on_eval:
        raise ValueError("--audit-eval plays Practice-eval pairs: --games practice-eval:i..j or set:practice-eval")
    if kind == "practice" and arg.isdigit() and int(arg) > 0:
        return [(Game("practice"), None, {})] * int(arg)
    if kind in ("practice-train", "practice-eval") and (m := re.fullmatch(r"(\d+)\.\.(\d+)", arg)):
        pairs, (i, j) = pair_sets.load(runs, kind), (int(m[1]), int(m[2]))
        if not 1 <= i <= j <= len(pairs):
            raise ValueError(f"{kind}:i..j plays pairs i to j of the {kind.capitalize()} Set, 1..{len(pairs)}")
        return [(Game("practice", pair=(p.tl, p.br)), p, {"pair_set": kind, "pair_n": p.n})
                for p in pairs[i - 1:j]]
    if spec == "set:practice-train":
        raise ValueError("the Practice-train Set plays through --games practice-train:i..j")
    if kind == "set" and arg:
        return [(Game("practice", pair=(p.tl, p.br)), p, {"pair_set": arg, "pair_n": p.n, "rep": rep})
                for p in pair_sets.load(runs, arg) for rep in range(1, repeat + 1)]
    raise ValueError(f"unknown --games {spec!r}")


def _player(path: Path, config: Config) -> tuple[str, dict[str, Any]]:
    """The Trial Agent's name and its manifest fields: settings, and `forked_from` for a fork."""
    settings = tomllib.loads(path.read_text())
    name = settings.pop("name", path.stem)
    if "kb" in settings:
        raise ValueError("a Trial Agent's Knowledge Base comes from --kb, not its TOML")
    if (source := settings.pop("fork", None)) is not None:
        if source not in config.players:
            raise ValueError(f"fork: no Roster Player {source!r} in the Roster config")
        source_settings = {k: v for k, v in config.players[source].items() if k != "kb"}
        settings = {**source_settings, **settings}
    players.check(settings)
    return name, settings | ({"forked_from": source} if source else {})


def _lessons(spec: str, settings: dict[str, Any], model: str) -> tuple[LessonBook | None, dict[str, Any]]:
    """`--lessons`: the starting book (None for none) and its manifest fields."""
    kind, _, source = spec.partition(":")
    if spec == "none":
        if any(k in settings for k in players.LESSONS_SETTINGS):
            raise ValueError("lessons_writer needs --lessons learn or ro:<path>")
        return None, {"lessons": spec}
    if spec == "learn":
        return LessonBook(), {"lessons": spec, "lessons_writer": players.lessons_writer(settings, model)[0]}
    if kind == "ro" and (m := re.fullmatch(r"(.+?)(?:@(\d+))?", source)) and m[1]:
        path = Path(m[1])
        if not path.is_file():
            raise ValueError(f"no Lessons at {path}")
        book = LessonBook.load(path, after=int(m[2]) if m[2] else None)
        return book, {"lessons": spec, "lessons_sha256": book.sha256,
                      "lessons_book": [{"id": x.id, "rule": x.rule, "examples": list(x.examples), "count": x.count}
                                       for x in book.lessons]}
    raise ValueError(f"--lessons must be none, learn or ro:<path>[@n], not {spec!r}")


def _fetch_daily_pair() -> record_daily.DailyPair:
    with httpx.Client(timeout=30, follow_redirects=True) as http:
        return record_daily.fetch_daily_pair(http)


def _finished(trace_path: Path) -> bool:
    return trace_path.exists() and any(e["event"] == "game_end" for e in read_trace(trace_path))


def _new_run_dir(root: Path, now: datetime) -> Path:
    """A run directory not used before, named by the run's UTC start (`-2`, `-3`, ... within one second)."""
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    return next(path for n in itertools.count(1)
                if not (path := root / (stamp if n == 1 else f"{stamp}-{n}")).exists())


def _register(path: Path, *, day: date, run_dir: str, flag: str, settings: str, purpose: str) -> None:
    """Append one audit run to the audit register."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(REGISTER_HEAD)
    cells = [day.isoformat(), run_dir, flag, settings, purpose]
    with path.open("a") as f:
        f.write("| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |\n")


def main(argv: list[str] | None = None, *, openrouter_transport: httpx.BaseTransport | None = None,
         jev_transport: httpx.BaseTransport | None = None,
         environment: Callable[[int], Environment] | None = None,
         daily_pair: Callable[[], record_daily.DailyPair] = _fetch_daily_pair) -> int:
    """`environment` (tests): play it instead of linxicon.com, given the Placement Budget."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--player", type=Path, required=True, help="the Trial Agent's TOML")
    parser.add_argument("--games", help="practice:N, practice-train:i..j or set:<name> "
                                        "(with --audit-eval: practice-eval:i..j or set:practice-eval)")
    parser.add_argument("--repeat", type=int, default=1, help="with set:<name>, play each pair this many times")
    parser.add_argument("--kb", default="none",
                        help="none | ro:<path>[@YYYY-MM-DD] | fork:<path>[@YYYY-MM-DD] (default: none)")
    parser.add_argument("--lessons", default="none",
                        help="none | learn | ro:<path>[@n] (default: none; see docs/lessons-trial.md)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    parser.add_argument("--budget", type=int, default=48, help="Placement Budget per Game")
    parser.add_argument("--audit-eval", action="store_true",
                        help="audit: play Practice-eval pairs (only once the Practice-eval Set is closed)")
    parser.add_argument("--allow-daily", action="store_true",
                        help="audit: play today's Daily (only once the Roster has finished it and --human-done is set)")
    parser.add_argument("--purpose", help="why an audit runs, for the audit register")
    args = parser.parse_args(argv)
    if (args.audit_eval or args.allow_daily) and not args.purpose:
        parser.error("an audit needs --purpose, for the audit register")
    if bool(args.games) == args.allow_daily:
        parser.error("give either --games or --allow-daily")
    if args.repeat < 1 or (args.repeat != 1 and not (args.games or "").startswith("set:")):
        parser.error("--repeat replays a pair set's pairs: use it with --games set:<name>")
    config = Config.load(args.config)
    if config.trial_cap_usd is None:
        parser.error(f"{args.config} has no [spend] trial_cap_usd, the trials' own spend cap")
    now = datetime.now(UTC)
    try:
        if args.audit_eval:
            if not (args.runs / CLOSED).exists():
                raise ValueError(f"--audit-eval: the Practice-eval Set is not closed (no {CLOSED} under the runs "
                                 "directory; run-eval writes it once every Practice-eval Player has finished)")
        if args.allow_daily:
            try:
                pair = daily_pair()
            except (record_daily.RecordError, httpx.HTTPError) as e:
                raise ValueError(f"--allow-daily: could not read today's Daily: {e}") from e
            day_dir = args.runs / "daily" / str(pair.game_id)
            if not (day_dir / "human_done").exists():
                raise ValueError(f"--allow-daily: Daily #{pair.game_id} is not marked --human-done yet")
            if unfinished := [p for p in config.players if not _finished(day_dir / p / "trace.jsonl")]:
                raise ValueError(f"--allow-daily: the Roster has not finished Daily #{pair.game_id}: "
                                 + ", ".join(unfinished))
            games = [(Game("daily"), None, {"daily": pair.game_id})]
            day, flag = date.fromisoformat(pair.date), f"--allow-daily (Daily #{pair.game_id})"
        else:
            games, day = _games(args.games, args.runs, args.repeat, audit_eval=args.audit_eval), now.date()
            flag = f"--audit-eval ({args.games})" if args.audit_eval else None
        name, settings = _player(args.player, config)
        if args.kb.partition(":")[0] not in ("none", "ro", "fork"):
            raise ValueError(f"--kb must be none, ro:<path> or fork:<path>, not {args.kb!r}")
        book, lessons_fields = _lessons(args.lessons, settings, config.model)
        run_dir = _new_run_dir(args.runs / "trials" / name, now)
        run = f"trial-{name}-{run_dir.name}"
        # Like the Roster's: today's Daily lines stay hidden, so a trial can't see results before --human-done.
        kb = players.open_kb(args.kb, run_dir / "kb.jsonl", before=day)
    except ValueError as e:
        parser.error(str(e))

    audit = args.allow_daily or args.audit_eval
    write_manifest(run_dir, player=name, trial=True, audit=audit, games=args.games or "daily", repeat=args.repeat,
                   kb=args.kb, budget=args.budget, purpose=args.purpose,
                   **(players.manifest_fields(settings) | lessons_fields))
    if audit:
        _register(args.runs / "audits.md", day=now.date(), run_dir=str(run_dir.relative_to(args.runs)), flag=flag,
                  settings=", ".join(f"{k}={v}" for k, v in settings.items()) + f", kb={args.kb}", purpose=args.purpose)
    guard = SpendGuard(args.runs / "ledger.jsonl", cap_usd=config.trial_cap_usd, reserve_usd=config.reserve_usd,
                       trial=True)
    with players.agent(settings, model=config.model, guard=guard, tags={"run": run, "player": name}, kb=kb,
                       openrouter_transport=openrouter_transport, jev_transport=jev_transport) as agent, \
            ExitStack() as writers:
        writer = None
        if book is not None:
            agent.lessons = book.lessons
        if args.lessons == "learn":
            writer_model, writer_effort = players.lessons_writer(settings, config.model)
            writer = writers.enter_context(OpenRouterClient(
                model=writer_model, reasoning_effort=writer_effort, transport=openrouter_transport,
                before_call=guard.before_call,
                on_usage=lambda usage: guard.record(usage, run=run, player=name, call="lessons")))
        for i, (game, set_pair, tags) in enumerate(games, 1):
            game_dir = run_dir / f"{i:02d}"
            with ExitStack() as stack:
                if set_pair:
                    stack.enter_context(pair_sets.hold(set_pair))
                trace = stack.enter_context(TraceWriter(game_dir / "trace.jsonl", player=name, game=game,
                                                        trial=True, audit=audit, **tags))
                if environment:
                    env = environment(args.budget)
                else:
                    jar = set_pair.jar if set_pair else game_dir / "jar.json"
                    env = LinxiconEnvironment(stack.enter_context(LinxiconClient(jar)), budget=args.budget)
                try:
                    play_game(env, game, agent, trace)
                except Exception as e:
                    print(f"run-trial: {name} stopped in {game_dir}: {e}", file=sys.stderr)
                    return 1
            if kb.writable:
                kb.record_game(read_trace(game_dir / "trace.jsonl"), game_id=f"{run}/{game_dir.name}",
                               day=day)
            if writer is not None:
                try:
                    learned = book.learn(writer, read_trace(game_dir / "trace.jsonl"))
                except (OpenRouterError, SpendCapReached) as e:
                    print(f"run-trial: {name} stopped after {game_dir}: the lessons writer failed: {e}",
                          file=sys.stderr)
                    return 1
                write_lessons(run_dir / "lessons.jsonl", book, game=f"{run}/{game_dir.name}", n=i,
                              applied=learned.applied, refused=learned.refused, error=learned.error,
                              request_id=learned.request_id)
                agent.lessons = book.lessons
    return 0


if __name__ == "__main__":
    sys.exit(main())
