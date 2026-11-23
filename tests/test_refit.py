"""The placed-word calibration refit, and a (J) Trial Agent playing with its own calibration map."""

import hashlib
import json

import httpx
import pytest

from linxicon_agent.agent.loop import Agent, play_game
from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.jev.calibration import CalibrationMap
from linxicon_agent.jev.fit import map_path
from linxicon_agent.jev.refit import fit_placed, main as refit_main
from linxicon_agent.runner import players
from linxicon_agent.trace.trace import TraceWriter, read_trace
from tests.test_agent import RecordedModel, candidate
from tests.test_run_trial import ScriptedJev, ScriptedModel, lab, run, trial_runs  # lab is a pytest fixture
from tests.test_value_agents import WORDS, RecordedJev

MAP = {"model": "typesafe/jev-1.14-20261014", "x": [0.0, 1.0], "y": [0.0, 0.5]}


def custom_map(directory):
    path = directory / "half.json"
    path.write_text(json.dumps(MAP))
    return path


def test_a_j_trial_agent_plays_with_its_own_calibration_map(lab):
    path = custom_map(lab)
    (lab / "J-half.toml").write_text(f'fork = "J-daily"\ncalibration = "{path}"\ntau = 0.0\n')
    assert run(lab, "--player", str(lab / "J-half.toml"), "--games", "practice:1",
               model=ScriptedModel(["note", "write"]), jev=ScriptedJev()) == 0
    [run_dir] = trial_runs(lab, "J-half")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    assert json.loads((run_dir / "manifest.json").read_text())["calibration_sha256"] == sha
    turns = [e for e in read_trace(next(run_dir.glob("*/trace.jsonl"))) if e["event"] == "turn"]
    assert all(t["jev"]["calibration_sha256"] == sha for t in turns)
    scored = next(c for c in turns[0]["candidates"] if "p" in c)
    assert list(scored["p"].values()) == pytest.approx([0.45, 0.45])  # ScriptedJev's raw 0.9 through y = x / 2


@pytest.mark.parametrize("settings, message", [
    ({"generator": "c", "calibration": "x.json"}, "calibration is for generator J"),
    ({"generator": "J", "calibration": "missing.json"}, "calibration must be the path of a calibration map"),
    ({"generator": "J", "calibration": 5}, "calibration must be the path of a calibration map"),
])
def test_player_settings_refuse_a_bad_calibration(settings, message):
    with pytest.raises(ValueError, match=message):
        players.check(settings)


def test_player_settings_refuse_a_map_for_another_jev_model(tmp_path):
    path = tmp_path / "other.json"
    path.write_text(json.dumps({**MAP, "model": "typesafe/jev-0.9"}))
    with pytest.raises(ValueError, match="is for typesafe/jev-0.9"):
        players.check({"generator": "J", "calibration": str(path)})


def roster_j_game(runs, name, pair_set, p):
    """One Roster (J) Game on the Fake: twenty/writing, won by `score`, scored by Jev's raw `p`."""
    model = RecordedModel({"candidates": [candidate(w, "twenty") for w in WORDS]})
    env = FakeEnvironment("twenty", "writing", {("score", "twenty"): 0.5, ("score", "writing"): 0.6})
    path = runs / pair_set / "J-off" / name / "trace.jsonl"
    with model.client() as llm, RecordedJev(p).client() as jev, \
            TraceWriter(path, player="J-off", game=Game("practice"), pair_set=pair_set, pair_n=1) as trace:
        play_game(env, Game("practice"), Agent(llm, generator="J", jev=jev,
                                               calibration=CalibrationMap.load(map_path()), tau=0.0), trace)


def test_the_refit_learns_from_placed_words_outside_practice_eval(tmp_path):
    runs = tmp_path / "runs"
    roster_j_game(runs, "01", "practice-train", {("twenty", "score"): 0.9, ("writing", "score"): 0.75})
    roster_j_game(runs, "02", "practice-train", {("twenty", "score"): 0.8, ("writing", "score"): 0.7})
    roster_j_game(runs, "03", "practice-eval", {("twenty", "score"): 0.3, ("writing", "score"): 0.2})

    result = fit_placed(runs)
    assert (result["games"], result["pairs"], result["links"]) == (2, 4, 4)  # practice-eval's Game is held out
    # Every placed pair Linked, so isotonic pools them into one block at their mean raw p; Practice-eval's
    # raw 0.2 and 0.3 would pull it down.
    assert (result["x"], result["y"]) == ([pytest.approx(0.7875)], [1.0])
    assert result["fit_on"].endswith("outside Practice-eval")

    out = tmp_path / "placed.json"
    assert refit_main(["--runs", str(runs), "--out", str(out)]) == 0
    assert CalibrationMap.load(out).model == "typesafe/jev-1.14-20261014"
    assert json.loads(out.read_text())["tau_matched"] == result["tau_matched"]
