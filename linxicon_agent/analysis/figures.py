"""The report's figure artifacts (spec §7): 6. learning curves; 7. failure cases with Board renders;
8. calibration. Each figure comes with the rows it plots, which the report writes as its table view."""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from linxicon_agent.analysis.games import KB_CONDITIONS, GameRecord
from linxicon_agent.analysis.stats import t975, wilson

Row = dict[str, Any]

GENERATORS = {"c": "(c) self-scored", "J": "(J) Jev-scored"}
FAILURE_KINDS = ["stopped", "game-cap-lost", "budget-lost"]
FAILURE_GROUPS = ["daily", "practice-eval"]

# The dataviz reference palette (light): categorical slots in fixed order, ink and surface.
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
MARKERS = ["o", "s", "^", "D"]  # secondary encoding: two slots sit below 3:1 contrast on the surface
SURFACE, INK, INK_2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
GENERATOR_STYLE = {g: (SERIES[i], MARKERS[i]) for i, g in enumerate(GENERATORS)}


def warmup_curve(games: Iterable[GameRecord]) -> list[Row]:
    """Practice-eval, per generator and Warm-up Checkpoint (0: KB off): mean Placements (unsolved at the
    Budget) with a 95% t-interval, and the solve rate with its Wilson interval."""
    points: dict[tuple[str, int], list[GameRecord]] = defaultdict(list)
    for g in games:
        if g.group != "practice-eval" or g.trial:
            continue
        gen, _, rest = g.player.partition("-")
        if gen in GENERATORS and (rest == "off" or (rest.startswith("cp") and rest[2:].isdigit())):
            points[(gen, 0 if rest == "off" else int(rest[2:]))].append(g)
    out = []
    for (gen, cp), played in sorted(points.items(), key=lambda x: (list(GENERATORS).index(x[0][0]), x[0][1])):
        placements = [g.placements_or_budget for g in played]
        n, m = len(placements), statistics.mean(placements)
        half = t975(n - 1) * statistics.stdev(placements) / math.sqrt(n) if n >= 2 else None
        rate = wilson(sum(g.solved for g in played), n)
        out.append({"generator": gen, "checkpoint": cp, "games": n, "placements_mean": m,
                    "placements_low": m - half if half is not None else None,
                    "placements_high": m + half if half is not None else None,
                    "solve_rate": rate[0], "solve_low": rate[1], "solve_high": rate[2]})
    return out


def daily_curve(games: Iterable[GameRecord]) -> list[Row]:
    """Each KB Player's Placements per Daily, in Daily order, with the running mean; and the human's, on the
    Dailies the KB Players played."""
    kb_players = {f"{gen}-{c}" for gen in GENERATORS for c in KB_CONDITIONS} | {"human"}
    by_player: dict[str, list[GameRecord]] = defaultdict(list)
    for g in games:
        if g.group == "daily" and not g.trial and g.player in kb_players:
            by_player[g.player].append(g)
    agent_days = {g.unit for p, played in by_player.items() if p != "human" for g in played}
    by_player["human"] = [g for g in by_player.get("human", []) if g.unit in agent_days]
    out = []
    for player in sorted(p for p in by_player if by_player[p]):
        total = 0
        for i, g in enumerate(sorted(by_player[player], key=lambda g: int(g.unit)), 1):
            total += g.placements_or_budget
            out.append({"player": player, "daily": str(g.unit), "placements": g.placements_or_budget,
                        "solved": g.solved, "running_mean": total / i})
    return out


def calibration(games: Iterable[GameRecord], bins: int = 10) -> list[Row]:
    """(c)'s self-reported and (J)'s Jev forecasts that a placed word Links to an Anchor word, binned, against
    how often the Link formed. Roster Games on Practice-eval and the Dailies."""
    binned: dict[tuple[str, int], list[tuple[float, bool]]] = defaultdict(list)
    for g in games:
        if g.trial or g.generator not in GENERATORS:
            continue
        for forecast, linked in g.forecasts:
            binned[(g.generator, min(bins - 1, int(forecast * bins)))].append((forecast, linked))
    out = []
    for (gen, b), xs in sorted(binned.items(), key=lambda x: (list(GENERATORS).index(x[0][0]), x[0][1])):
        out.append({"generator": gen, "bin_low": round(b / bins, 6), "bin_high": round((b + 1) / bins, 6),
                    "forecasts": len(xs), "predicted_mean": statistics.mean(f for f, _ in xs),
                    "linked_rate": sum(linked for _, linked in xs) / len(xs)})
    return out


def failure_cases(games: Iterable[GameRecord], n: int) -> list[GameRecord]:
    """Up to `n` unsolved Roster agent Games, taking each way to fail in turn (stopped, Board full, Budget
    used), Dailies first, so the few renders cover every kind."""
    queues = {kind: sorted((g for g in games if g.outcome == kind and g.player != "human" and not g.trial
                            and g.group in FAILURE_GROUPS),
                           key=lambda g: (FAILURE_GROUPS.index(g.group), g.id))
              for kind in FAILURE_KINDS}
    out: list[GameRecord] = []
    while len(out) < n and any(queues.values()):
        for kind in FAILURE_KINDS:
            if queues[kind] and len(out) < n:
                out.append(queues[kind].pop(0))
    return out


def failure_rows(cases: list[GameRecord]) -> list[Row]:
    return [{"player": g.player, "group": g.group, "unit": g.unit, "pair": f"{g.pair[0]} → {g.pair[1]}",
             "outcome": g.outcome, "placements": g.placements, "board": board_name(g), "trace": g.id} for g in cases]


def board_name(g: GameRecord) -> str:
    return f"{g.group}-{g.unit}-{g.player}".replace("/", "_")


def artifacts(games: list[GameRecord], runs: Path, out: Path,
              boards: int) -> list[tuple[str, str, list[Row], str, list[str]]]:
    """Draw the figures under `out`: (heading, CSV name, rows, note, image paths relative to `out`)."""
    out.mkdir(parents=True, exist_ok=True)
    warmup, daily, calib = warmup_curve(games), daily_curve(games), calibration(games)
    plot_warmup(warmup, out / "6-warmup-curve")
    plot_daily(daily, out / "6-daily-curve")
    plot_calibration(calib, out / "8-calibration")
    cases = failure_cases(games, boards)
    if cases:  # Chrome only when there is a Board to draw
        from linxicon_agent.analysis.boards import render_boards
        render_boards(runs, {board_name(g): g.id for g in cases}, out / "boards")
    return [
        ("6. Learning curves: warm-up (Practice-eval)", "6-warmup-curve", warmup,
         ("Mean Placements (unsolved at the Budget) and solve rate by Warm-up Checkpoint; 0 is KB off. "
          "Bands: 95% t-interval and Wilson interval."), ["6-warmup-curve.png"]),
        ("6. Learning curves: Dailies", "6-daily-curve", daily,
         "Each KB Player's running mean Placements over the Dailies, with the human for reference.",
         ["6-daily-curve.png"]),
        ("7. Failure cases", "7-failure-cases", failure_rows(cases),
         "Unsolved Roster agent Games, one of each way to fail in turn; each Board as it ended.",
         [f"boards/{board_name(g)}.png" for g in cases]),
        ("8. Calibration", "8-calibration", calib,
         ("Forecast that the placed word Links to an Anchor word, binned, against how often it did "
          "(Pair Score ≥ 0.3995). On the diagonal is well calibrated."), ["8-calibration.png"]),
    ]


def _axes(ax: Any, *, xlabel: str, ylabel: str) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=INK_2, labelsize=9)
    ax.set_xlabel(xlabel, color=INK_2, fontsize=9)
    ax.set_ylabel(ylabel, color=INK_2, fontsize=9)


def _figure(ncols: int, title: str) -> tuple[Any, list[Any]]:
    fig, axes = plt.subplots(1, ncols, figsize=(5 * ncols, 3.8), facecolor=SURFACE, squeeze=False)
    fig.suptitle(title, color=INK, fontsize=11, x=0.02, ha="left")
    return fig, list(axes[0])


def _legend_below(fig: Any, ax: Any) -> None:
    """One legend for the figure, under the panels, so it never covers a line."""
    handles, labels = ax.get_legend_handles_labels()
    if handles:
        fig.legend(handles, labels, loc="lower center", ncol=len(handles), frameon=False, fontsize=8,
                   labelcolor=INK_2)
        fig.subplots_adjust(bottom=0.2)


def _save(fig: Any, path: Path) -> None:
    fig.tight_layout(rect=(0, 0.07 if fig.legends else 0, 1, 1))
    for suffix in (".png", ".svg"):
        fig.savefig(path.with_suffix(suffix), dpi=200, facecolor=SURFACE)
    plt.close(fig)


def _series(ax: Any, xs: list[float], ys: list[float], color: str, marker: str, label: str,
            band: tuple[list[float], list[float]] | None = None) -> None:
    if band:
        ax.fill_between(xs, *band, color=color, alpha=0.12, linewidth=0)
    ax.plot(xs, ys, color=color, linewidth=2, marker=marker, markersize=6, markeredgecolor=SURFACE,
            markeredgewidth=1.5, label=label)


def _end_labels(ax: Any, gap_points: float = 11) -> None:
    """Label each line at its last point, in ink, nudged apart vertically so no two labels overlap."""
    ends = [(line.get_xdata()[-1], line.get_ydata()[-1], line.get_label()) for line in ax.get_lines()
            if len(line.get_xdata()) and not line.get_label().startswith("_") and line.get_marker() != "None"]
    px = [ax.transData.transform((x, y))[1] for x, y, _ in ends]
    gap = gap_points * ax.figure.dpi / 72
    placed: list[float] = []
    for i in sorted(range(len(ends)), key=lambda i: px[i]):
        placed.append(max(px[i], placed[-1] + gap) if placed else px[i])
        x, y, label = ends[i]
        ax.annotate(label, (x, y), xytext=(6, (placed[-1] - px[i]) * 72 / ax.figure.dpi),
                    textcoords="offset points", va="center", fontsize=8, color=INK_2)


def plot_warmup(rows: list[Row], path: Path) -> None:
    fig, (left, right) = _figure(2, "Warm-up curve on Practice-eval (Checkpoint 0 = KB off)")
    for gen, label in GENERATORS.items():
        pts = [r for r in rows if r["generator"] == gen]
        color, marker = GENERATOR_STYLE[gen]
        xs = [r["checkpoint"] for r in pts]
        ci = [r for r in pts if r["placements_low"] is not None]
        _series(left, xs, [r["placements_mean"] for r in pts], color, marker, label)
        if ci:
            left.fill_between([r["checkpoint"] for r in ci], [r["placements_low"] for r in ci],
                              [r["placements_high"] for r in ci], color=color, alpha=0.12, linewidth=0)
        _series(right, xs, [r["solve_rate"] for r in pts], color, marker, label,
                ([r["solve_low"] for r in pts], [r["solve_high"] for r in pts]))
    _axes(left, xlabel="Warm-up Checkpoint (Practice-train Games)", ylabel="Mean Placements (lower is better)")
    _axes(right, xlabel="Warm-up Checkpoint (Practice-train Games)", ylabel="Solve rate")
    right.set_ylim(0, 1.02)
    for ax in (left, right):
        _end_labels(ax)
    _legend_below(fig, left)
    _save(fig, path)


def plot_daily(rows: list[Row], path: Path) -> None:
    fig, axes = _figure(2, "Learning over the Dailies: running mean Placements per KB condition")
    days = sorted({r["daily"] for r in rows}, key=int)
    x = {d: i for i, d in enumerate(days)}
    human = [r for r in rows if r["player"] == "human"]
    for ax, (gen, label) in zip(axes, GENERATORS.items(), strict=True):
        if human:
            ax.plot([x[r["daily"]] for r in human], [r["running_mean"] for r in human], color=INK_2,
                    linewidth=1.5, linestyle="--", label="human")
        for i, (cond, name) in enumerate(KB_CONDITIONS.items()):
            pts = [r for r in rows if r["player"] == f"{gen}-{cond}"]
            _series(ax, [x[r["daily"]] for r in pts], [r["running_mean"] for r in pts], SERIES[i], MARKERS[i], name)
        _axes(ax, xlabel="Daily", ylabel="Running mean Placements (lower is better)")
        ax.set_title(label, color=INK, fontsize=10, loc="left")
        ax.set_xticks(range(len(days)), days)
        _end_labels(ax)
    _legend_below(fig, axes[0])
    _save(fig, path)


def plot_calibration(rows: list[Row], path: Path) -> None:
    fig, (ax,) = _figure(1, "Calibration: forecast Link vs Link formed")
    ax.plot([0, 1], [0, 1], color=INK_2, linewidth=1, linestyle="--", label="perfect calibration")
    for gen, label in GENERATORS.items():
        pts = [r for r in rows if r["generator"] == gen]
        color, marker = GENERATOR_STYLE[gen]
        _series(ax, [r["predicted_mean"] for r in pts], [r["linked_rate"] for r in pts], color, marker, label)
    _axes(ax, xlabel="Forecast probability of a Link (bin mean)", ylabel="Share that Linked")
    ax.set_xlim(0, 1.05)
    ax.set_ylim(0, 1.05)
    _end_labels(ax)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK_2, loc="upper left")
    _save(fig, path)
