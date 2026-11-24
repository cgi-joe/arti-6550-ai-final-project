"""`report`: the report's 9 artifacts (spec §7), as Markdown plus one CSV per table and figure.

    uv run report [--runs runs] [--out runs/report] [--include-trials] [--boards 6]

1. Generator ladder, on Daily and Practice-eval; 2. KB grid (Daily); 3. (c) vs (J), matched;
4. KB effect by hint kind; 5. cost and latency; 6. learning curves (warm-up and Dailies);
7. failure cases with Board renders (`--boards`, 0 for none); 8. calibration (figures in `figures`); 9. the
Pilot's repeat check (within-pair variance). Trial and audit Games are left out unless `--include-trials`;
the repeat check (trial Games) is always given, and every audit run is listed either way. It runs on partial data: a Player or
Daily that hasn't played yet is simply absent, and paired tests use the units both Players share.
"""

from __future__ import annotations

import argparse
import csv
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from linxicon_agent.analysis import figures
from linxicon_agent.analysis.games import KB_CONDITIONS, GameRecord, load_games
from linxicon_agent.analysis.stats import (
    paired_placements,
    paired_solves,
    variance_split,
    wilson,
)
from linxicon_agent.runner.run_train import CHECKPOINTS

LADDER = ["a", "b", "c-off", "J-off"]
JOINED = ["N-off", "N-list", "P"]  # joined the Roster after the freeze (docs/local-scorer.md): fewer Dailies
FILTER_REASONS = ["on_board", "refused", "duplicate", "format", "kb_invalid"]
GROUP_ORDER = ["daily", "practice-eval", "practice-train"]

Row = dict[str, Any]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="report", description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--out", type=Path, default=Path("runs/report"))
    parser.add_argument("--include-trials", action="store_true", help="count trial and audit Games too")
    parser.add_argument("--boards", type=int, default=6, help="failure cases to render (0: none)")
    args = parser.parse_args(argv)
    every = load_games(args.runs, include_trials=True)
    games = every if args.include_trials else [g for g in every if not g.trial]
    write_report(games, [g for g in every if g.audit], repeat_check(every, args.runs), args.runs, args.out,
                 boards=args.boards)
    print(f"Wrote {args.out / 'report.md'} from {len(games)} Games")
    return 0


def by_player(games: Iterable[GameRecord], group: str) -> dict[str, list[GameRecord]]:
    """A group's Games by Player. A trial's Player is labelled `<name> (trial)`, apart from any Roster Player."""
    out: dict[str, list[GameRecord]] = defaultdict(list)
    for g in games:
        if g.group == group:
            out[f"{g.player} (trial)" if g.trial else g.player].append(g)
    return out


def by_unit(games: list[GameRecord]) -> dict[tuple[Any, int], GameRecord]:
    """A Player's Games keyed for pairing: (unit, k) for its k-th Game on that unit, so a trial's repeats
    and reruns of one pair stay apart, and pair rep for rep."""
    out: dict[tuple[Any, int], GameRecord] = {}
    seen: Counter[Any] = Counter()
    for g in sorted(games, key=lambda g: g.id):
        seen[g.unit] += 1
        out[(g.unit, seen[g.unit])] = g
    return out


def summary_row(group: str, player: str, games: list[GameRecord]) -> Row:
    solved = [g for g in games if g.solved]
    rate = wilson(len(solved), len(games))
    return {"group": group, "player": player, "games": len(games), "won": len(solved),
            "budget_lost": sum(g.outcome == "budget-lost" for g in games),
            "game_cap_lost": sum(g.outcome == "game-cap-lost" for g in games),
            "stopped": sum(g.outcome == "stopped" for g in games),
            "solve_rate": rate[0], "solve_low": rate[1], "solve_high": rate[2],
            "placements_solved": mean(g.placements for g in solved),
            "placements_all": mean(g.placements_or_budget for g in games),
            "placements_median": statistics.median(g.placements_or_budget for g in games),
            "chain": mean(g.chain for g in solved)}


def summary_rows(group: str, players: dict[str, list[GameRecord]], order: list[str]) -> list[Row]:
    return [summary_row(group, p, players[p]) for p in order if p in players]


def paired_row(group: str, a: str, b: str, players: dict[str, list[GameRecord]]) -> Row | None:
    """A − B on the units both played (negative Placements: A did better)."""
    if a not in players or b not in players:
        return None
    ga, gb = by_unit(players[a]), by_unit(players[b])
    solves = paired_solves({u: g.solved for u, g in ga.items()}, {u: g.solved for u, g in gb.items()})
    places = paired_placements({u: g.placements_or_budget for u, g in ga.items()},
                               {u: g.placements_or_budget for u, g in gb.items()})
    if not places.n:
        return None
    return {"group": group, "a": a, "b": b, "units": places.n,
            "solve_diff": solves.diff, "solve_low": solves.low, "solve_high": solves.high,
            "only_a": solves.only_a, "only_b": solves.only_b, "mcnemar_p": solves.p,
            "placements_diff": places.mean_diff, "placements_low": places.low, "placements_high": places.high,
            "fewer": places.fewer, "more": places.more, "tied": places.tied, "wilcoxon_p": places.p}


def paired_rows(group: str, pairs: Iterable[tuple[str, str]], players: dict[str, list[GameRecord]]) -> list[Row]:
    return [r for a, b in pairs if (r := paired_row(group, a, b, players))]


def hint_row(group: str, player: str, games: list[GameRecord]) -> Row:
    placed = [x for g in games for x in g.hinted]
    hinted = [x for x in placed if x[0]]
    other = [x for x in placed if not x[0]]
    return {"group": group, "player": player, "games": len(games), "placements": len(placed),
            "hinted": len(hinted), **{k: sum(x[0] == k for x in hinted) for k in ("bridge", "partner", "hub")},
            "hinted_share": len(hinted) / len(placed) if placed else None,
            "hinted_link_rate": mean(x[1] == "linked" for x in hinted),
            "other_link_rate": mean(x[1] == "linked" for x in other)}


def cost_row(group: str, player: str, games: list[GameRecord]) -> Row:
    n, placements = len(games), sum(g.placements for g in games)
    usd = sum(g.llm_usd + g.jev_usd for g in games)
    turns, candidates = sum(g.turns for g in games), sum(g.candidates for g in games)
    filtered = {r: sum(g.filtered[r] for g in games) for r in FILTER_REASONS}
    return {"group": group, "player": player, "games": n,
            "llm_usd_per_game": sum(g.llm_usd for g in games) / n, "jev_usd_per_game": sum(g.jev_usd for g in games) / n,
            "usd_per_game": usd / n, "usd_per_placement": usd / placements if placements else None,
            "seconds_median": statistics.median(g.seconds for g in games),
            "llm_seconds_per_turn": sum(g.llm_seconds for g in games) / turns if turns else None,
            "candidates": candidates,
            "filtered_share": sum(filtered.values()) / candidates if candidates else None,
            **{f"filtered_{r}": filtered[r] / candidates if candidates else None for r in FILTER_REASONS}}


def groups(games: Iterable[GameRecord]) -> list[str]:
    present = {g.group for g in games}
    return [g for g in GROUP_ORDER if g in present] + sorted(present - set(GROUP_ORDER))


def tables(games: list[GameRecord]) -> list[tuple[str, str, list[Row], str]]:
    """(artifact heading, CSV name, rows, note) in report order."""
    daily, evals = by_player(games, "daily"), by_player(games, "practice-eval")
    rungs = list(zip(LADDER[1:], LADDER, strict=False))
    kb_players = [f"{gen}-{c}" for gen in ("c", "J") for c in KB_CONDITIONS]
    c_vs_j = ([("daily", f"c-{c}", f"J-{c}") for c in KB_CONDITIONS]
              + [("practice-eval", "c-off", "J-off")]
              + [("practice-eval", f"c-cp{n}", f"J-cp{n}") for n in CHECKPOINTS])
    hints, costs = [], []
    for group in groups(games):
        players = by_player(games, group)
        for player in sorted(players, key=natural):
            played = players[player]
            if any(g.kb for g in played):
                hints.append(hint_row(group, player, played))
            if player != "human":
                costs.append(cost_row(group, player, played))
    return [
        ("1. Generator ladder: Daily", "1-ladder-daily", summary_rows("daily", daily, LADDER + ["human"]), ""),
        ("1. Generator ladder: Daily, paired", "1-ladder-daily-paired",
         paired_rows("daily", rungs + [(p, "human") for p in LADDER], daily),
         "A − B on the Dailies both played. Negative Placements: A used fewer."),
        ("1b. Joined Players: Daily", "1b-joined-daily", summary_rows("daily", daily, JOINED + ["J-off", "human"]),
         "N-off, N-list and P joined the Roster on Nov 24, after the freeze, so they have fewer Dailies."),
        ("1b. Joined Players: Daily, paired", "1b-joined-daily-paired",
         paired_rows("daily", [("N-off", "J-off"), ("N-list", "N-off"), ("P", "N-list")] + [(p, "human") for p in JOINED], daily),
         "A − B on the Dailies both played."),
        ("1. Generator ladder: Practice-eval", "1-ladder-practice-eval",
         summary_rows("practice-eval", evals, LADDER), ""),
        ("1. Generator ladder: Practice-eval, paired", "1-ladder-practice-eval-paired",
         paired_rows("practice-eval", rungs, evals), "A − B on the pairs both played."),
        ("2. KB grid (Daily)", "2-kb-grid", summary_rows("daily", daily, kb_players),
         "Players: generator-condition; " + ", ".join(f"`{k}` = {v}" for k, v in KB_CONDITIONS.items()) + "."),
        ("2. KB grid (Daily), each condition vs off", "2-kb-grid-paired",
         paired_rows("daily", [(f"{gen}-{c}", f"{gen}-off") for gen in ("c", "J") for c in list(KB_CONDITIONS)[1:]],
                     daily), ""),
        ("3. (c) vs (J), matched", "3-c-vs-J",
         [r for group, a, b in c_vs_j if (r := paired_row(group, a, b, by_player(games, group)))],
         "(c) − (J) on the units both played, per KB condition (Daily) and per Checkpoint (Practice-eval)."),
        ("4. KB effect by hint kind", "4-kb-hints", hints,
         "Placements whose turn took a KB hint, by kind, and their link rate against the Player's other Placements."),
        ("5. Cost and latency (agents)", "5-cost", costs,
         "Per Game: OpenRouter cost (LLM and Jev) and wall time. `filtered_*`: share of Candidates filtered, by reason."),
    ]


def run_dir(g: GameRecord) -> str:
    return g.id.rsplit("/", 2)[0]


def repeat_check(games: Iterable[GameRecord], runs: Path) -> list[GameRecord]:
    """The repeat check's Games (spec §7): for each trial Player, its fullest complete run that replayed a pair
    of a Pair Set more than once, the latest on a tie. Complete: every Game the run started was scored, so a run
    cut short, or with a Game lost to an infrastructure incident, isn't used. Audit runs never count."""
    by_run: dict[str, list[GameRecord]] = defaultdict(list)
    for g in games:
        if g.trial and not g.audit and isinstance(g.unit, int):
            by_run[run_dir(g)].append(g)
    chosen: dict[str, tuple[int, str]] = {}  # Player -> (scored Games, run directory)
    for run, played in by_run.items():
        repeated = max(Counter((g.group, g.unit) for g in played).values()) > 1
        complete = len(played) == len(list((runs / run).glob("*/trace.jsonl")))
        if repeated and complete:
            player = played[0].player
            chosen[player] = max(chosen.get(player, (0, "")), (len(played), run))
    return [g for _, run in sorted(chosen.values(), key=lambda x: x[1])
            for g in sorted(by_run[run], key=lambda g: g.id)]


def repeat_tables(games: list[GameRecord]) -> list[tuple[str, str, list[Row], str]]:
    """Artifact 9 as (heading, CSV name, rows, note), like `tables`: Placements per rep, and the variance split."""
    per_pair, splits = [], []
    for player in sorted({g.player for g in games}, key=natural):
        played = [g for g in games if g.player == player]
        pairs: dict[Any, list[GameRecord]] = defaultdict(list)
        for g in played:
            pairs[(g.group, g.unit)].append(g)
        placements = {k: [g.placements_or_budget for g in reps] for k, reps in pairs.items()}
        for k, reps in sorted(pairs.items()):
            ys = placements[k]
            per_pair.append({"player": player, "pair": "/".join(reps[0].pair), "reps": len(reps),
                             "won": sum(g.solved for g in reps), "placements": ", ".join(map(str, ys)),
                             "mean": mean(ys), "sd": statistics.stdev(ys) if len(ys) > 1 else None})
        split = variance_split(list(placements.values()))
        if split:
            splits.append({"player": player, "run": run_dir(played[0]), "games": len(played), "pairs": len(pairs),
                           "within": split.within, "between": split.between, "total": split.total,
                           "sampling_share": split.sampling_share})
    return [
        ("9. Repeat check: Placements per rep", "9-repeat-check", per_pair,
         ("The Pilot's repeat check (spec §7): trial Players replaying the same Pair Set pairs, each pair on its "
          "own cookie. Placements per rep (each replay of the pair) in play order; unsolved at the Placement "
          "Budget.")),
        ("9. Repeat check: variance split", "9-repeat-check-split", splits,
         ("`within`: mean within-pair variance of Placements, i.e. the model's sampling; `between`: variance of "
          "the pair means; `sampling_share` = within / total. The rest of the spread is pair difficulty.")),
    ]


def write_report(games: list[GameRecord], audits: list[GameRecord], repeats: list[GameRecord], runs: Path, out: Path,
                 *, boards: int = 6) -> None:
    out.mkdir(parents=True, exist_ok=True)
    lines = ["# Linxicon agent: report tables", "",
             (f"Generated {datetime.now(UTC).isoformat(timespec='seconds')} from `{runs}`: {len(games)} scored Games "
             f"({', '.join(f'{g}: {sum(x.group == g for x in games)}' for g in groups(games))}). "
             "Unsolved Games count at the full Placement Budget (48) in `placements_all`; a stopped Game is unsolved. "
             "Paired tests: exact McNemar for solves (Newcombe's 95% CI on the difference), exact Wilcoxon "
             "signed-rank for Placements (95% t-interval on the mean difference)."), ""]
    for heading, name, rows, note in tables(games):
        write_csv(out / f"{name}.csv", rows)
        lines += [f"## {heading}", ""] + ([note, ""] if note else []) + markdown(rows) + [""]
    for heading, name, rows, note, images in figures.artifacts(games, runs, out, boards):
        write_csv(out / f"{name}.csv", rows)
        lines += [f"## {heading}", "", note, ""] + [f"![{name}]({image})" for image in images] + [""]
        lines += ["<details><summary>Table</summary>", ""] + markdown(rows) + ["", "</details>", ""]
    for heading, name, rows, note in repeat_tables(repeats):
        write_csv(out / f"{name}.csv", rows)
        lines += [f"## {heading}", "", note, ""] + markdown(rows) + [""]
    lines += ["## Audit runs", ""] + audit_lines(audits, runs)
    (out / "report.md").write_text("\n".join(lines) + "\n")


def audit_lines(audits: list[GameRecord], runs: Path) -> list[str]:
    run_dirs: dict[str, int] = defaultdict(int)
    for g in audits:
        run_dirs[run_dir(g)] += 1
    lines = [f"- `{d}`: {n} Games" for d, n in sorted(run_dirs.items())] or ["No audit Games in the Traces."]
    register = runs / "audits.md"
    if register.is_file():
        lines += ["", "The audit register (`audits.md`):", "", register.read_text().rstrip()]
    return lines + [""]


def natural(name: str) -> list[Any]:
    """Sort key putting c-cp5 before c-cp10 before c-cp100."""
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", name)]


def mean(xs: Iterable[float]) -> float | None:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def write_csv(path: Path, rows: list[Row]) -> None:
    with path.open("w", newline="") as f:
        if not rows:
            return
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows({k: round(v, 6) if isinstance(v, float) else ("" if v is None else v)
                          for k, v in r.items()} for r in rows)


def cell(key: str, v: Any) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        if "usd" in key:
            return f"{v:.4f}"
        if key.endswith("_p") or "rate" in key or "share" in key or key.startswith(("solve", "filtered")):
            return f"{v:.3f}"
        return f"{v:.1f}"
    return str(v)


def markdown(rows: list[Row]) -> list[str]:
    if not rows:
        return ["No Games yet."]
    keys = [k for k in rows[0] if k != "group" or len({r["group"] for r in rows}) > 1]
    return (["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
            + ["| " + " | ".join(cell(k, r[k]) for k in keys) + " |" for r in rows])


if __name__ == "__main__":
    raise SystemExit(main())
