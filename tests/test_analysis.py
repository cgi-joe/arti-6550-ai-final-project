"""Analysis (S13): Games loaded from a runs directory, the statistics, and the report."""

import csv
import json

import pytest

from linxicon_agent.analysis import report
from linxicon_agent.analysis.games import load_games
from linxicon_agent.analysis.stats import (
    paired_placements,
    paired_solves,
    variance_split,
    wilson,
)

T0 = "2026-11-20T14:00:00.000+00:00"


def write_game(runs, rel, *, player, tl="hot", br="cold", game_type="practice", placements=(), status=None,
               chain=None, turn_cost=0.0, jev_cost=None, ended_at="2026-11-20T14:01:40.000+00:00",
               end_with=None, **tags):
    """A Trace under `runs/rel`: one agent turn before each Placement (unless `player` is human).

    `placements` are `(word, outcome)`, or `(word, outcome, kb_hint)` for a turn that took a KB hint.
    `status` writes a `game_end`; `end_with` writes a final `incident` of that error type instead."""
    path = runs / rel / "trace.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    events = [{"event": "game_start", "at": T0, "player": player,
               "game": {"type": game_type, "pair": None if game_type == "daily" else [tl, br]},
               "tl": tl, "br": br, "budget": tags.pop("budget", 48), **tags}]
    for n, (word, outcome, *hint) in enumerate(placements, 1):
        if player != "human":
            turn = {"event": "turn", "at": T0, "generator": "c", "n": n, "selected": word,
                    "candidates": [{"word": word, "filter_reason": None},
                                   {"word": tl, "filter_reason": "on_board"}],
                    "kb_hints": {"hub_words": []} if hint else None, "kb_hint": hint[0] if hint else None,
                    "llm": {"cost_usd": turn_cost, "latency_ms": 2000.0}}
            if jev_cost is not None:
                turn["jev"] = {"cost_usd": jev_cost}
            events.append(turn)
        events.append({"event": "placement", "at": T0, "n": n, "word": word, "outcome": outcome,
                       "reason": "invalid" if outcome == "refused" else None, "scores": [], "added": [],
                       "evicted": [], "status": "in_progress", "placements_used": n})
    if status:
        events.append({"event": "game_end", "at": ended_at, "status": status, "chain": chain,
                       "placements_used": len(placements), "board_words": 2 + len(placements)})
    if end_with:
        events.append({"event": "incident", "at": ended_at, "error": "stopped", "error_type": end_with})
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    return path


def test_loads_won_and_lost_games_with_placements_counted_two_ways(tmp_path):
    write_game(tmp_path, "practice-eval/c-off/01", player="c-off", pair_set="practice-eval", pair_n=1,
               placements=[("warm", "linked"), ("x", "refused"), ("tepid", "linked")], status="won",
               chain=["hot", "warm", "tepid", "cold"], turn_cost=0.001, jev_cost=0.0005)
    write_game(tmp_path, "practice-eval/c-off/02", player="c-off", pair_set="practice-eval", pair_n=2,
               placements=[("warm", "unlinked")], status="budget-lost")
    games = {g.unit: g for g in load_games(tmp_path)}
    won, lost = games[1], games[2]
    assert (won.player, won.group, won.pair, won.outcome) == ("c-off", "practice-eval", ("hot", "cold"), "won")
    assert (won.placements, won.placements_or_budget, won.chain) == (3, 3, 4)
    assert won.llm_usd == pytest.approx(0.003) and won.jev_usd == pytest.approx(0.0015)
    assert won.seconds == pytest.approx(100.0)
    assert (lost.outcome, lost.placements, lost.placements_or_budget, lost.chain) == ("budget-lost", 1, 48, None)


def test_daily_games_pair_by_day_and_stay_hidden_until_human_done(tmp_path):
    for day in ("1011", "1012"):
        for player in ("human", "b"):
            write_game(tmp_path, f"daily/{day}/{player}", player=player, game_type="daily",
                       placements=[("warm", "linked")], status="won", chain=["hot", "warm", "cold"])
    (tmp_path / "daily/1011/human_done").touch()
    write_game(tmp_path, "dry-run/1011/b", player="b", game_type="daily", placements=[("warm", "linked")],
               status="won", chain=["hot", "warm", "cold"])
    loaded = {(g.unit, g.player) for g in load_games(tmp_path) if g.group == "daily"}
    assert loaded == {("1011", "human"), ("1011", "b"), ("1012", "human")}
    assert all(not g.id.startswith("dry-run/") for g in load_games(tmp_path))


def test_stopped_games_score_as_unsolved_and_infrastructure_stops_are_not_scored(tmp_path):
    write_game(tmp_path, "practice-eval/a/01", player="a", pair_set="practice-eval", pair_n=1,
               placements=[("warm", "unlinked")], end_with="CandidateExhausted")
    write_game(tmp_path, "practice-eval/a/02", player="a", pair_set="practice-eval", pair_n=2,
               placements=[("warm", "unlinked")], end_with="OpenRouterError")
    write_game(tmp_path, "practice-eval/a/03", player="a", pair_set="practice-eval", pair_n=3,
               placements=[("warm", "unlinked")])
    (tmp_path / "practice-eval/a/04").mkdir()
    (tmp_path / "practice-eval/a/04/trace.jsonl").touch()  # interrupted before its first line
    [stopped] = load_games(tmp_path)
    assert (stopped.unit, stopped.outcome, stopped.placements, stopped.placements_or_budget) == (1, "stopped", 1, 48)


def test_trial_and_audit_games_are_left_out_unless_asked_for(tmp_path):
    write_game(tmp_path, "trials/seen-c/20261119/01", player="seen-c", pair_set="practice-train", pair_n=1,
               placements=[("warm", "linked")], status="won", chain=["hot", "warm", "cold"], trial=True,
               audit=False)
    write_game(tmp_path, "trials/check/20261121/01", player="check", pair_set="practice-eval", pair_n=1,
               placements=[("warm", "linked")], status="won", chain=["hot", "warm", "cold"], trial=True,
               audit=True)
    assert load_games(tmp_path) == []
    games = {g.player: g for g in load_games(tmp_path, include_trials=True)}
    assert (games["seen-c"].trial, games["seen-c"].audit) == (True, False)
    assert (games["check"].trial, games["check"].audit) == (True, True)


def test_trial_games_are_all_counted_and_kept_apart_from_roster_players(tmp_path):
    # Random Practice pairs (no pair_n), --repeat 2 on one pair, a second run of the same trial, and an
    # audit trial named like a Roster Player: none may overwrite another Game.
    for i, (tl, br) in enumerate([("hot", "cold"), ("up", "down")], 1):
        write_game(tmp_path, f"trials/rand/20261119/{i:02d}", player="rand", tl=tl, br=br, trial=True, **won_in(3))
    for run in ("20261119", "20261120"):
        for rep in (1, 2):
            write_game(tmp_path, f"trials/rep/{run}/{rep:02d}", player="rep", pair_set="s", pair_n=1, rep=rep,
                       trial=True, **won_in(2 + rep))
    write_game(tmp_path, "practice-eval/c-off/01", player="c-off", pair_set="practice-eval", pair_n=1, **won_in(5))
    write_game(tmp_path, "trials/c-off/20261121/01", player="c-off", pair_set="practice-eval", pair_n=1,
               trial=True, audit=True, **LOST)
    games = load_games(tmp_path, include_trials=True)
    players = {p: len(gs) for p, gs in report.by_player(games, "practice").items()}
    assert players == {"rand (trial)": 2}
    rep = report.by_player(games, "s")["rep (trial)"]
    assert len(rep) == 4 and len(report.by_unit(rep)) == 4
    evals = report.by_player(games, "practice-eval")
    assert {p: len(gs) for p, gs in evals.items()} == {"c-off": 1, "c-off (trial)": 1}


def test_a_trial_daily_pairs_on_its_daily_and_stays_hidden_until_human_done(tmp_path):
    write_game(tmp_path, "daily/1011/human", player="human", game_type="daily", **won_in(4))
    write_game(tmp_path, "trials/b-trial/20261121/01", player="b-trial", game_type="daily", trial=True, daily=1011,
               **won_in(5))
    assert [g.player for g in load_games(tmp_path, include_trials=True)] == ["human"]
    (tmp_path / "daily/1011/human_done").touch()
    units = {(g.player, g.unit) for g in load_games(tmp_path, include_trials=True)}
    assert units == {("human", "1011"), ("b-trial", "1011")}


def test_an_unsolved_game_counts_at_its_own_placement_budget(tmp_path):
    write_game(tmp_path, "trials/short/20261121/01", player="short", trial=True, budget=20, **LOST)
    [game] = load_games(tmp_path, include_trials=True)
    assert (game.budget, game.placements_or_budget) == (20, 20)


def test_records_kb_hint_placements_filtered_candidates_and_llm_latency(tmp_path):
    write_game(tmp_path, "daily/1011/c-daily", player="c-daily", game_type="daily",
               placements=[("warm", "linked", "partner"), ("x", "refused", None), ("tepid", "linked", "hub")],
               status="won", chain=["hot", "warm", "tepid", "cold"])
    write_game(tmp_path, "daily/1011/human", player="human", game_type="daily",
               placements=[("warm", "linked")], status="won", chain=["hot", "warm", "cold"])
    (tmp_path / "daily/1011/human_done").touch()
    games = {g.player: g for g in load_games(tmp_path)}
    agent, human = games["c-daily"], games["human"]
    assert agent.kb and not human.kb
    assert agent.hinted == (("partner", "linked"), (None, "refused"), ("hub", "linked"))
    assert (agent.candidates, dict(agent.filtered)) == (6, {"on_board": 3})
    assert (agent.turns, agent.llm_seconds) == (3, pytest.approx(6.0))
    assert (human.turns, human.candidates, human.hinted) == (0, 0, ())


def test_wilson_interval_matches_worked_examples():
    # Newcombe (1998), Table I: 15/148 -> 0.0624 to 0.1605; 0/20 -> 0 to 0.1611
    assert wilson(15, 148) == pytest.approx((15 / 148, 0.0624, 0.1605), abs=5e-5)
    assert wilson(0, 20) == pytest.approx((0, 0, 0.1611), abs=5e-5)
    assert wilson(0, 0) is None


def test_paired_placements_give_the_mean_difference_with_a_t_interval_and_an_exact_wilcoxon_p():
    # Worked by hand. diffs 1, 2, 3, -4, 5: mean 1.4, sd 3.3615, t(4) = 2.7764.
    # Exact Wilcoxon: W- = 4, and 7 of the 32 sign patterns have W- <= 4, so p = 14/32.
    a = {1: 11, 2: 12, 3: 13, 4: 6, 5: 15, 9: 30}  # pair 9 isn't shared, so it's left out
    b = {1: 10, 2: 10, 3: 10, 4: 10, 5: 10}
    r = paired_placements(a, b)
    assert (r.n, r.fewer, r.more, r.tied) == (5, 1, 4, 0)
    assert (r.mean_diff, r.low, r.high, r.p) == pytest.approx((1.4, -2.774, 5.574, 0.4375), abs=1e-3)
    # diffs 1..10: t(9) = 2.2622, and only the all-positive pattern (and its mirror) is as extreme: p = 2/1024
    r = paired_placements({n: 10 + n for n in range(1, 11)}, {n: 10 for n in range(1, 11)})
    assert (r.mean_diff, r.low, r.high, r.p) == pytest.approx((5.5, 3.334, 7.666, 2 / 1024), abs=1e-3)


def test_wilcoxon_drops_zero_differences_and_gives_tied_differences_their_mean_rank():
    # diffs 0, 2, -2, 2, 2: four nonzero of rank 2.5 each, W- = 2.5; 5 of 16 patterns have W- <= 2.5
    r = paired_placements({1: 5, 2: 7, 3: 3, 4: 7, 5: 7}, {n: 5 for n in range(1, 6)})
    assert (r.n, r.fewer, r.more, r.tied) == (5, 1, 3, 1)
    assert (r.mean_diff, r.p) == pytest.approx((0.8, 10 / 16))


def test_paired_solves_use_the_exact_mcnemar_test_on_discordant_units():
    # A alone solves 6 of 10, never the reverse: p = 2 * (1/2)^6. Difference 0.6, with Newcombe's (1998)
    # method 10 interval, worked by hand: Wilson 10/10 is 0.7225 to 1 and 4/10 is 0.1682 to 0.6873; no Game is
    # unsolved by both, so phi = 0. Low 0.6 - sqrt(0.2775^2 + 0.2873^2), high 0.6 + sqrt(0^2 + 0.2318^2).
    a = {n: True for n in range(1, 11)}
    b = {n: n > 6 for n in range(1, 11)}
    r = paired_solves(a, b)
    assert (r.n, r.only_a, r.only_b) == (10, 6, 0)
    assert (r.diff, r.low, r.high, r.p) == pytest.approx((0.6, 0.2006, 0.8318, 2 / 64), abs=1e-4)
    r = paired_solves({1: True, 2: False, 3: False, 4: True}, {1: False, 2: True, 3: True, 4: True})
    assert (r.only_a, r.only_b, r.p) == (1, 2, 1.0)


def test_paired_solves_with_no_discordant_units_still_have_an_interval():
    # Both solve all 5: the Wald interval would be [0, 0]. Wilson 5/5 is 0.5655 to 1, so +/- 0.4345.
    r = paired_solves({n: True for n in range(1, 6)}, {n: True for n in range(1, 6)})
    assert (r.diff, r.low, r.high, r.p) == pytest.approx((0.0, -0.4345, 0.4345, 1.0), abs=1e-4)


def test_variance_split_compares_the_spread_within_pairs_to_the_total():
    # Worked by hand: pairs (1, 3) and (5, 7) each have variance 2; all four have variance 20/3; the pair
    # means 2 and 6 have variance 8. So sampling is 2 / (20/3) = 0.3 of the spread.
    v = variance_split([[1, 3], [5, 7]])
    assert (v.within, v.total, v.between, v.sampling_share) == pytest.approx((2, 20 / 3, 8, 0.3))
    # A pair played once has no within-pair variance; it still counts in the total.
    v = variance_split([[1, 3], [10]])
    assert (v.within, v.total) == pytest.approx((2, 67 / 3))  # 1, 3, 10: mean 14/3, squares sum to 134/3
    assert variance_split([[4], [5]]) is None


def won_in(k):
    return {"placements": [(f"w{i}", "linked") for i in range(k)], "status": "won",
            "chain": ["hot", "w0", "cold"]}


LOST = {"placements": [("w0", "unlinked")], "status": "budget-lost"}


def rows(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def test_report_writes_the_table_artifacts_and_lists_audit_runs(tmp_path):
    runs, out = tmp_path / "runs", tmp_path / "out"
    # Two Dailies; (b) wins both in 4 and 6, (a) loses one and wins the other in 10, the human wins in 5 and 7.
    for day, results in {"1011": {"a": LOST, "b": won_in(4), "human": won_in(5)},
                         "1012": {"a": won_in(10), "b": won_in(6), "human": won_in(7)}}.items():
        for player, result in results.items():
            write_game(runs, f"daily/{day}/{player}", player=player, game_type="daily", turn_cost=0.001, **result)
        (runs / "daily" / day / "human_done").touch()
    write_game(runs, "daily/1011/c-daily", player="c-daily", game_type="daily",
               placements=[("w0", "unlinked", "hub"), ("w1", "linked", "partner"), ("w2", "linked", None)],
               status="won", chain=["hot", "w1", "cold"])
    write_game(runs, "trials/check/20261121T0100Z/01", player="check", pair_set="practice-eval", pair_n=1,
               trial=True, audit=True, **won_in(3))
    (runs / "audits.md").write_text("| 2026-11-21 | trials/check.toml | reproduce a bug |\n")

    assert report.main(["--runs", str(runs), "--out", str(out), "--boards", "0"]) == 0

    ladder = {r["player"]: r for r in rows(out / "1-ladder-daily.csv")}
    assert [r for r in ladder] == ["a", "b", "human"]  # the rungs that played, in ladder order
    assert (ladder["a"]["games"], ladder["a"]["won"], ladder["a"]["budget_lost"]) == ("2", "1", "1")
    assert float(ladder["a"]["placements_all"]) == pytest.approx(29.0)  # (48 + 10) / 2
    assert float(ladder["a"]["placements_solved"]) == pytest.approx(10.0)
    assert float(ladder["b"]["solve_low"]) == pytest.approx(0.3424, abs=1e-4)  # Wilson 2/2
    paired = {(r["a"], r["b"]): r for r in rows(out / "1-ladder-daily-paired.csv")}
    b_vs_a = paired[("b", "a")]
    assert (b_vs_a["units"], b_vs_a["fewer"], b_vs_a["more"]) == ("2", "2", "0")
    assert float(b_vs_a["placements_diff"]) == pytest.approx(-24.0)  # (4 - 48 + 6 - 10) / 2
    assert float(paired[("b", "human")]["placements_diff"]) == pytest.approx(-1.0)

    [hints] = rows(out / "4-kb-hints.csv")
    assert (hints["player"], hints["placements"], hints["hinted"]) == ("c-daily", "3", "2")
    assert (hints["partner"], hints["hub"], hints["bridge"]) == ("1", "1", "0")
    assert float(hints["hinted_link_rate"]) == pytest.approx(0.5)
    assert float(hints["other_link_rate"]) == pytest.approx(1.0)

    cost = {(r["group"], r["player"]): r for r in rows(out / "5-cost.csv")}
    assert ("daily", "human") not in cost  # cost and latency are agents only
    assert float(cost[("daily", "b")]["usd_per_game"]) == pytest.approx(0.005)  # (4 + 6) turns x 0.001 / 2

    text = (out / "report.md").read_text()
    for heading in ("Generator ladder", "KB grid", "(c) vs (J)", "KB effect by hint kind", "Cost and latency",
                    "Audit runs"):
        assert heading in text
    assert "trials/check/20261121T0100Z" in text and "reproduce a bug" in text


def test_report_gives_the_repeat_check_from_each_players_fullest_repeat_run(tmp_path):
    runs, out = tmp_path / "runs", tmp_path / "out"
    # An early run cut short after one Game, then the full run: 2 pairs x 2 reps.
    write_game(runs, "trials/pilot-x/20261118T1000Z/01", player="pilot-x", pair_set="rep-set", pair_n=1, rep=1,
               trial=True, **won_in(30))
    results = {(1, 1): won_in(1), (1, 2): won_in(3), (2, 1): won_in(5), (2, 2): LOST}
    for i, ((n, rep), result) in enumerate(results.items(), 1):
        write_game(runs, f"trials/pilot-x/20261118T2000Z/{i:02d}", player="pilot-x", tl=f"s{n}", br=f"t{n}",
                   pair_set="rep-set", pair_n=n, rep=rep, trial=True, **result)
    # A later, larger run on newer code that lost a Game to an infrastructure incident isn't complete.
    for i in range(1, 6):
        write_game(runs, f"trials/pilot-x/20261119T1000Z/{i:02d}", player="pilot-x", pair_set="rep-set",
                   pair_n=1 + i % 2, rep=i, trial=True, **(won_in(9) if i < 5 else {"placements": [("w0", "linked")]}))
    # Not repeat checks: a trial that plays each pair once, even across two Pair Sets with the same pair numbers,
    # and an audit that replays one pair.
    for i, pair_set in enumerate(("rep-set", "other-set"), 1):
        write_game(runs, f"trials/once/20261118T2000Z/{i:02d}", player="once", pair_set=pair_set, pair_n=1, rep=1,
                   trial=True, **won_in(2))
    for i in (1, 2):
        write_game(runs, f"trials/check/20261121T0100Z/{i:02d}", player="check", pair_set="rep-set", pair_n=1,
                   rep=i, trial=True, audit=True, **won_in(2))

    assert report.main(["--runs", str(runs), "--out", str(out), "--boards", "0"]) == 0

    per_pair = rows(out / "9-repeat-check.csv")
    assert [(r["player"], r["pair"], r["placements"], r["won"]) for r in per_pair] == [
        ("pilot-x", "s1/t1", "1, 3", "2"), ("pilot-x", "s2/t2", "5, 48", "1")]
    [split] = rows(out / "9-repeat-check-split.csv")
    assert (split["player"], split["run"], split["games"]) == ("pilot-x", "trials/pilot-x/20261118T2000Z", "4")
    # Pair 1: 1, 3 (variance 2); pair 2: 5, 48 (variance 924.5); all four (mean 14.25): 1526.75 / 3.
    assert float(split["within"]) == pytest.approx(463.25)
    assert float(split["total"]) == pytest.approx(1526.75 / 3, abs=1e-5)
    assert float(split["sampling_share"]) == pytest.approx(463.25 * 3 / 1526.75, abs=1e-5)
    assert "Repeat check" in (out / "report.md").read_text()
