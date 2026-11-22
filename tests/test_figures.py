"""Analysis (S13), the figure artifacts: learning curves, failure cases with Board renders, calibration."""

import csv
import json
import shutil

import pytest
from test_analysis import LOST, won_in, write_game

from linxicon_agent.analysis import figures, report
from linxicon_agent.analysis.games import load_games


def rows(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def eval_game(runs, player, n, result):
    write_game(runs, f"practice-eval/{player}/{n:02d}", player=player, pair_set="practice-eval", pair_n=n, **result)


def test_the_warmup_curve_starts_from_kb_off_and_follows_the_checkpoints(tmp_path):
    for n, result in enumerate([won_in(10), LOST], 1):  # 10 and 48: mean 29
        eval_game(tmp_path, "c-off", n, result)
    for n, result in enumerate([won_in(4), won_in(6)], 1):
        eval_game(tmp_path, "c-cp25", n, result)
    eval_game(tmp_path, "J-cp5", 1, won_in(3))
    curve = figures.warmup_curve(load_games(tmp_path))
    points = {(r["generator"], r["checkpoint"]): r for r in curve}
    assert list(points) == [("c", 0), ("c", 25), ("J", 5)]
    assert (points[("c", 0)]["games"], points[("c", 0)]["placements_mean"]) == (2, pytest.approx(29.0))
    # t(1) = 12.706, sd of (4, 6) = 1.414: 5 +/- 12.706 * 1.414 / sqrt 2
    assert (points[("c", 25)]["placements_low"], points[("c", 25)]["placements_high"]) == pytest.approx(
        (5 - 12.706, 5 + 12.706), abs=1e-3)
    assert points[("c", 0)]["solve_rate"] == 0.5
    assert points[("J", 5)]["placements_low"] is None  # one Game: no interval


def test_the_daily_curve_is_each_kb_player_s_running_mean_over_the_dailies(tmp_path):
    for day, placed in (("1012", 6), ("1011", 10), ("1013", 2)):
        write_game(tmp_path, f"daily/{day}/c-daily", player="c-daily", game_type="daily", **won_in(placed))
        write_game(tmp_path, f"daily/{day}/human", player="human", game_type="daily", **won_in(5))
        write_game(tmp_path, f"daily/{day}/b", player="b", game_type="daily", **won_in(5))
        (tmp_path / "daily" / day / "human_done").touch()
    write_game(tmp_path, "daily/1010/human", player="human", game_type="daily", **won_in(30))  # no agent played it
    (tmp_path / "daily/1010/human_done").touch()
    curve = figures.daily_curve(load_games(tmp_path))
    c = [(r["daily"], r["placements"], r["running_mean"]) for r in curve if r["player"] == "c-daily"]
    assert c == [("1011", 10, 10.0), ("1012", 6, 8.0), ("1013", 2, 6.0)]
    assert {r["player"] for r in curve} == {"c-daily", "human"}  # KB Players, and the human for reference
    assert [r["daily"] for r in curve if r["player"] == "human"] == ["1011", "1012", "1013"]


def write_forecast_game(runs, rel, *, player, generator, turns):
    """A Practice-eval Trace whose turns forecast the placed word's Links to the Anchor Pair.

    `turns`: (forecast for start, forecast for target, Pair Score with start, Pair Score with target)."""
    path = runs / rel / "trace.jsonl"
    path.parent.mkdir(parents=True)
    events = [{"event": "game_start", "at": "2026-11-20T14:00:00+00:00", "player": player, "game": {"type": "practice"},
               "tl": "hot", "br": "cold", "budget": 48, "pair_set": "practice-eval", "pair_n": 1}]
    for n, (ps, pt, ss, st) in enumerate(turns, 1):
        word = f"w{n}"
        candidate = {"word": word, "filter_reason": None, "P_S": ps, "P_T": pt}
        if generator == "J":
            candidate |= {"p": {"hot": ps, "cold": pt}, "p_kb": {}}
        else:
            candidate |= {"p_start": ps, "p_target": pt}
        events.append({"event": "turn", "at": "2026-11-20T14:00:00+00:00", "generator": generator, "n": n,
                       "anchor": {"start": "hot", "target": "cold"}, "candidates": [candidate], "selected": word})
        events.append({"event": "placement", "at": "2026-11-20T14:00:00+00:00", "n": n, "word": word,
                       "outcome": "linked", "reason": None, "scores": [["hot", ss], ["cold", st]],
                       "added": [[word, "hot", ss]] if ss >= 0.3995 else [], "evicted": [], "placements_used": n})
    events.append({"event": "game_end", "at": "2026-11-20T14:01:00+00:00", "status": "budget-lost", "chain": None,
                   "placements_used": len(turns)})
    path.write_text("".join(json.dumps(e) + "\n" for e in events))


def test_calibration_bins_each_forecast_against_whether_the_link_formed(tmp_path):
    # Linked means a Pair Score of at least 0.3995.
    write_forecast_game(tmp_path, "practice-eval/J-off/01", player="J-off", generator="J",
                        turns=[(0.95, 0.15, 0.50, 0.10), (0.91, 0.12, 0.30, 0.3995)])
    write_forecast_game(tmp_path, "practice-eval/c-off/01", player="c-off", generator="c",
                        turns=[(0.85, 0.05, 0.60, 0.20)])
    bins = {(r["generator"], r["bin_low"]): r for r in figures.calibration(load_games(tmp_path))}
    j_top, j_low = bins[("J", 0.9)], bins[("J", 0.1)]
    assert (j_top["forecasts"], j_top["predicted_mean"], j_top["linked_rate"]) == (2, pytest.approx(0.93), 0.5)
    assert (j_low["forecasts"], j_low["linked_rate"]) == (2, 0.5)
    assert (bins[("c", 0.8)]["linked_rate"], bins[("c", 0.0)]["linked_rate"]) == (1.0, 0.0)


def test_failure_cases_are_unsolved_agent_games_covering_each_way_to_fail(tmp_path):
    write_game(tmp_path, "practice-eval/a/01", player="a", pair_set="practice-eval", pair_n=1, **LOST)
    write_game(tmp_path, "practice-eval/a/02", player="a", pair_set="practice-eval", pair_n=2, **LOST)
    write_game(tmp_path, "practice-eval/b/01", player="b", pair_set="practice-eval", pair_n=1,
               placements=[("w0", "unlinked")], end_with="CandidateExhausted")
    write_game(tmp_path, "practice-eval/b/02", player="b", pair_set="practice-eval", pair_n=2, **won_in(3))
    write_game(tmp_path, "daily/1011/human", player="human", game_type="daily", **LOST)
    (tmp_path / "daily/1011/human_done").touch()
    cases = figures.failure_cases(load_games(tmp_path), 2)
    assert [(g.player, g.outcome) for g in cases] == [("b", "stopped"), ("a", "budget-lost")]


@pytest.mark.skipif(not shutil.which("google-chrome"), reason="Chrome required for the Board renders")
def test_report_draws_the_figures_and_renders_failure_boards(tmp_path):
    runs, out = tmp_path / "runs", tmp_path / "out"
    eval_game(runs, "c-off", 1, won_in(5))
    eval_game(runs, "c-cp5", 1, LOST)
    write_forecast_game(runs, "practice-eval/J-off/01", player="J-off", generator="J", turns=[(0.9, 0.1, 0.5, 0.1)])

    assert report.main(["--runs", str(runs), "--out", str(out), "--boards", "1"]) == 0

    for name in ("6-warmup-curve", "6-daily-curve", "8-calibration"):
        assert (out / f"{name}.png").stat().st_size > 0 and (out / f"{name}.svg").is_file()
        assert (out / f"{name}.csv").is_file()
    [case] = rows(out / "7-failure-cases.csv")
    assert case["player"] in ("c-cp5", "J-off")
    board = (out / "boards" / f"{case['board']}.svg").read_text()
    assert "<svg" in board and "hot" in board and "cold" in board
    assert (out / "boards" / f"{case['board']}.png").stat().st_size > 0
    text = (out / "report.md").read_text()
    for heading in ("Learning curves", "Failure cases", "Calibration"):
        assert heading in text
    assert f"boards/{case['board']}.png" in text and "6-warmup-curve.png" in text
