"""run-train: the Practice-KB trainers play the Practice-train Set on the Fake, taking Warm-up Checkpoints."""

import json

import httpx
import pytest

from linxicon_agent.env.environment import FakeEnvironment
from linxicon_agent.runner.run_train import main
from linxicon_agent.trace.trace import read_trace
from tests.test_run_daily import SCORES
from tests.test_run_trial import ScriptedJev, ScriptedModel, pair_set


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")


ROSTER = """
model = "anthropic/claude-haiku-5.5"
rate = 2.5

[spend]
cap_usd = {cap}
reserve_usd = 0.001
trial_cap_usd = 5.0

[players.c-off]
generator = "c"

[players.c-practice]
generator = "c"
kb = "practice-frozen"

[players.c-practice-daily]
generator = "c"
kb = "practice-daily"

[players.J-practice]
generator = "J"
kb = "practice-frozen"
"""


@pytest.fixture
def lab(tmp_path):
    """A Roster config and a recorded Practice-train Set of 6 pairs (the Fake plays them all as twenty/writing)."""
    (tmp_path / "roster.toml").write_text(ROSTER.format(cap=25.0))
    pair_set(tmp_path, "practice-train", [("twenty", "writing")] * 6)
    return tmp_path


def fake(pair, budget):
    return FakeEnvironment("twenty", "writing", SCORES, budget=budget)


def run(lab, *args, model=None):
    return main(["--config", str(lab / "roster.toml"), "--runs", str(lab / "runs"), *args],
                openrouter_transport=httpx.MockTransport(model or ScriptedModel(["note", "write"])),
                jev_transport=httpx.MockTransport(ScriptedJev()), environment=fake)


def kb_games(path):
    return [x["game"] for x in map(json.loads, path.read_text().splitlines()) if x["kind"] == "game"]


def test_a_trainer_plays_the_set_in_order_writing_its_kb_and_taking_checkpoint_5(lab):
    assert run(lab, "--generators", "c", "--to", "5") == 0

    train = lab / "runs" / "practice-train" / "c"
    games = sorted(train.glob("*/trace.jsonl"))
    assert [p.parent.name for p in games] == ["001", "002", "003", "004", "005"]
    starts = [read_trace(p)[0] for p in games]
    assert [(s["pair_set"], s["pair_n"], s["player"]) for s in starts] == [
        ("practice-train", n, "train-c") for n in range(1, 6)]
    assert all(read_trace(p)[-1]["event"] == "game_end" for p in games)
    assert kb_games(train / "kb.jsonl") == [f"practice-train/c/{n:03d}" for n in range(1, 6)]
    assert [p.name for p in (train / "checkpoints").iterdir()] == ["5.jsonl"]
    assert (train / "checkpoints" / "5.jsonl").read_text() == (train / "kb.jsonl").read_text()


def test_running_again_continues_from_the_first_unplayed_pair_and_keeps_checkpoints(lab):
    assert run(lab, "--generators", "c", "--to", "5") == 0
    train = lab / "runs" / "practice-train" / "c"
    checkpoint_5 = (train / "checkpoints" / "5.jsonl").read_text()

    model = ScriptedModel(["note", "write"])
    assert run(lab, "--generators", "c", "--to", "6", model=model) == 0

    assert model.calls == 2  # pair 6 only: note, then write wins
    assert kb_games(train / "kb.jsonl") == [f"practice-train/c/{n:03d}" for n in range(1, 7)]
    assert (train / "checkpoints" / "5.jsonl").read_text() == checkpoint_5


def test_an_unfinished_game_is_played_again_and_writes_the_kb_once(lab, capsys):
    (lab / "roster.toml").write_text(ROSTER.format(cap=0.0035))  # 3 calls of $0.001: stops in pair 2
    assert run(lab, "--generators", "c", "--to", "2") == 1
    assert "spend cap" in capsys.readouterr().err
    train = lab / "runs" / "practice-train" / "c"
    assert kb_games(train / "kb.jsonl") == ["practice-train/c/001"]

    (lab / "roster.toml").write_text(ROSTER.format(cap=25.0))
    assert run(lab, "--generators", "c", "--to", "2") == 0

    stopped = read_trace(train / "002" / "trace.stopped-1.jsonl")
    assert stopped[-1]["event"] == "incident" and stopped[-1]["error_type"] == "SpendCapReached"
    replayed = read_trace(train / "002" / "trace.jsonl")
    assert replayed[0]["event"] == "game_start" and replayed[-1]["event"] == "game_end"
    assert kb_games(train / "kb.jsonl") == ["practice-train/c/001", "practice-train/c/002"]


def test_a_game_stopped_by_candidate_exhausted_counts_as_unsolved_and_is_not_replayed(lab, capsys):
    assert run(lab, "--generators", "c", "--to", "1", model=ScriptedModel([])) == 0  # only Board words
    train = lab / "runs" / "practice-train" / "c"
    stopped = read_trace(train / "001" / "trace.jsonl")
    assert stopped[-1]["event"] == "incident" and stopped[-1]["error_type"] == "CandidateExhausted"
    assert "train-c: pair 1 stopped (CandidateExhausted): unsolved" in capsys.readouterr().out
    assert kb_games(train / "kb.jsonl") == ["practice-train/c/001"]  # a played Game, so the KB learns from it

    model = ScriptedModel(["note", "write"])
    assert run(lab, "--generators", "c", "--to", "2", model=model) == 0
    assert model.calls == 2  # pair 2 only
    assert read_trace(train / "001" / "trace.jsonl") == stopped
    assert not list((train / "001").glob("trace.stopped-*"))
    assert kb_games(train / "kb.jsonl") == ["practice-train/c/001", "practice-train/c/002"]


def test_both_trainers_play_on_the_roster_spend_cap(lab):
    assert run(lab, "--to", "1") == 0

    for g in ("c", "J"):
        assert read_trace(lab / "runs" / "practice-train" / g / "001" / "trace.jsonl")[-1]["event"] == "game_end"
    lines = [json.loads(x) for x in (lab / "runs" / "ledger.jsonl").read_text().splitlines()]
    assert {x["player"] for x in lines} == {"train-c", "train-J"}
    assert all(x["run"] == "practice-train" and "trial" not in x for x in lines)
    manifest = json.loads((lab / "runs" / "practice-train" / "J" / "manifest.json").read_text())
    assert manifest["player"] == "train-J" and "calibration_sha256" in manifest


def test_a_trainer_plays_with_its_roster_players_settings(lab, capsys):
    roster = (lab / "roster.toml").read_text()
    (lab / "roster.toml").write_text(roster.replace('kb = "practice-daily"', 'kb = "practice-daily"\ntau = 0.3'))
    with pytest.raises(SystemExit):
        run(lab, "--generators", "c", "--to", "1")
    assert "Practice-KB (c) Players differ in settings" in capsys.readouterr().err

    (lab / "roster.toml").write_text(roster.replace('kb = "practice-frozen"', 'kb = "practice-frozen"\ntau = 0.3')
                                     .replace('kb = "practice-daily"', 'kb = "practice-daily"\ntau = 0.3'))
    assert run(lab, "--generators", "c", "--to", "1") == 0
    assert json.loads((lab / "runs" / "practice-train" / "c" / "manifest.json").read_text())["tau"] == 0.3


@pytest.mark.parametrize("args, message", [
    (["--to", "7"], "--to must be 1..6"),
    (["--to", "0"], "--to must be 1..6"),
    (["--generators", "a", "--to", "1"], "only c and J train"),
])
def test_bad_arguments_are_refused(lab, capsys, args, message):
    with pytest.raises(SystemExit):
        run(lab, *args)
    assert message in capsys.readouterr().err


def test_training_waits_for_the_recorded_set(tmp_path, capsys):
    (tmp_path / "roster.toml").write_text(ROSTER.format(cap=25.0))
    with pytest.raises(SystemExit):
        run(tmp_path, "--to", "1")
    assert "no pair set 'practice-train'" in capsys.readouterr().err
