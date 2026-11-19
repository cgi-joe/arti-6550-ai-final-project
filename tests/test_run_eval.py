"""run-eval: the Practice-eval Players play the Practice-eval Set on the Fake, then close it."""

import json

import httpx
import pytest

from linxicon_agent.env.environment import FakeEnvironment
from linxicon_agent.runner import run_trial
from linxicon_agent.runner.run_eval import main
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
cap_usd = 25.0
reserve_usd = 0.001
trial_cap_usd = 5.0

[players.a]
generator = "a"

[players.b]
generator = "b"

[players.c-off]
generator = "c"

[players.J-off]
generator = "J"

[players.c-practice]
generator = "c"
kb = "practice-frozen"
tau = 0.3

[players.J-practice]
generator = "J"
kb = "practice-frozen"
"""

LADDER = ["a", "b", "c-off", "J-off"]
CHECKPOINT_PLAYERS = [f"{g}-cp{n}" for g in ("c", "J") for n in (5, 10, 20, 25, 50, 75, 100)]
KB_LINE = "".join(json.dumps(x) + "\n" for x in [  # a one-Game Knowledge Base
    {"kind": "game", "game": "practice-train/c/001", "type": "practice", "day": "2026-11-18"},
    {"kind": "pair", "a": "note", "b": "twenty", "score": 0.6, "linked": True, "game": "practice-train/c/001",
     "type": "practice", "day": "2026-11-18"}])


@pytest.fixture
def lab(tmp_path):
    """A Roster config and a recorded Practice-eval Set of 2 pairs (the Fake plays them as twenty/writing)."""
    (tmp_path / "roster.toml").write_text(ROSTER)
    pair_set(tmp_path, "practice-eval", [("twenty", "writing")] * 2)
    return tmp_path


def checkpoints(lab, upto=100):
    """Warm-up Checkpoints 5..upto for (c) and (J), as run-train leaves them."""
    for g in ("c", "J"):
        for n in (5, 10, 20, 25, 50, 75, 100):
            if n <= upto:
                path = lab / "runs" / "practice-train" / g / "checkpoints" / f"{n}.jsonl"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(KB_LINE)


def fake(pair, budget):
    return FakeEnvironment("twenty", "writing", SCORES, budget=budget)


def run(lab, *args, model=None):
    return main(["--config", str(lab / "roster.toml"), "--runs", str(lab / "runs"), *args],
                openrouter_transport=httpx.MockTransport(model or ScriptedModel(["note", "write"])),
                jev_transport=httpx.MockTransport(ScriptedJev()), environment=fake)


def eval_dir(lab):
    return lab / "runs" / "practice-eval"


def test_every_practice_eval_player_plays_every_pair_then_the_set_is_closed(lab, capsys):
    checkpoints(lab)
    assert run(lab) == 0

    played = sorted(p.name for p in eval_dir(lab).iterdir() if p.is_dir())
    assert played == sorted(LADDER + CHECKPOINT_PLAYERS)
    for player in played:
        starts = [read_trace(eval_dir(lab) / player / f"{n:02d}" / "trace.jsonl")[0] for n in (1, 2)]
        assert [(s["player"], s["pair_set"], s["pair_n"]) for s in starts] == [
            (player, "practice-eval", 1), (player, "practice-eval", 2)]
    closed = json.loads((eval_dir(lab) / "closed").read_text())
    assert closed["pairs"] == 2 and sorted(closed["players"]) == sorted(LADDER + CHECKPOINT_PLAYERS)
    assert "the Practice-eval Set is closed" in capsys.readouterr().out

    lines = [json.loads(x) for x in (lab / "runs" / "ledger.jsonl").read_text().splitlines()]
    assert {x["player"] for x in lines} == set(LADDER + CHECKPOINT_PLAYERS)
    assert all(x["run"] == "practice-eval" and "trial" not in x for x in lines)


def test_a_checkpoint_player_plays_its_trainers_settings_and_a_read_only_checkpoint(lab):
    checkpoints(lab)
    model = ScriptedModel(["note", "write"])
    assert run(lab, "--players", "c-cp25,J-cp100", model=model) == 0

    hints = [s["knowledge_base"]["known_partners"] for s in model.states if "knowledge_base" in s]
    assert len(hints) == len(model.states) and hints[0] == {"twenty": ["note"]}  # the Checkpoint's, every turn

    c25 = json.loads((eval_dir(lab) / "c-cp25" / "manifest.json").read_text())
    assert (c25["generator"], c25["tau"], c25["kb"], c25["budget"]) == ("c", 0.3, "checkpoint:25", 48)
    j100 = json.loads((eval_dir(lab) / "J-cp100" / "manifest.json").read_text())
    assert (j100["generator"], j100["kb"]) == ("J", "checkpoint:100") and "calibration_sha256" in j100
    for g, n in (("c", 25), ("J", 100)):  # nothing learned: the Checkpoint is untouched
        assert (lab / "runs" / "practice-train" / g / "checkpoints" / f"{n}.jsonl").read_text() == KB_LINE


def test_checkpoint_players_wait_for_their_checkpoint_and_the_set_stays_open(lab, capsys):
    checkpoints(lab, upto=25)
    assert run(lab) == 0

    out = capsys.readouterr().out
    assert "c-cp50: waiting for Warm-up Checkpoint 50" in out and "J-cp100: waiting for Warm-up Checkpoint 100" in out
    assert "12/18 Practice-eval Players finished" in out and "c-cp75 (2 pairs)" in out
    assert not (eval_dir(lab) / "closed").exists()
    assert not (eval_dir(lab) / "c-cp50").exists()

    checkpoints(lab)
    model = ScriptedModel(["note", "write"])
    assert run(lab, "--players", "c-cp50", model=model) == 0
    assert model.calls == 4  # c-cp50's 2 pairs only: note, then write wins
    assert not (eval_dir(lab) / "closed").exists()

    assert run(lab) == 0  # the rest
    assert (eval_dir(lab) / "closed").exists()


def test_running_again_continues_a_player_from_its_first_unfinished_pair(lab):
    (lab / "roster.toml").write_text(ROSTER.replace("cap_usd = 25.0", "cap_usd = 0.0035"))  # stops in pair 2
    assert run(lab, "--players", "a") == 1
    first = read_trace(eval_dir(lab) / "a" / "01" / "trace.jsonl")
    assert first[-1]["event"] == "game_end"

    (lab / "roster.toml").write_text(ROSTER)
    model = ScriptedModel(["note", "write"])
    assert run(lab, "--players", "a", model=model) == 0
    assert model.calls == 2  # pair 2 only, from a fresh retry
    assert read_trace(eval_dir(lab) / "a" / "01" / "trace.jsonl") == first
    stopped = read_trace(eval_dir(lab) / "a" / "02" / "trace.stopped-1.jsonl")
    assert stopped[-1]["event"] == "incident" and stopped[-1]["error_type"] == "SpendCapReached"
    assert read_trace(eval_dir(lab) / "a" / "02" / "trace.jsonl")[-1]["event"] == "game_end"


def test_a_game_stopped_by_candidate_exhausted_is_finished_and_unsolved(lab, capsys):
    assert run(lab, "--players", "a", model=ScriptedModel([])) == 0  # only Board words
    assert "a: pair 1 stopped (CandidateExhausted): unsolved" in capsys.readouterr().out
    model = ScriptedModel(["note", "write"])
    assert run(lab, "--players", "a", model=model) == 0
    assert model.calls == 0
    assert not list((eval_dir(lab) / "a").glob("*/trace.stopped-*"))


def test_a_closed_set_is_not_played_again(lab, capsys):
    checkpoints(lab)
    assert run(lab) == 0
    model = ScriptedModel(["note", "write"])
    with pytest.raises(SystemExit):
        run(lab, "--players", "a", model=model)
    assert "the Practice-eval Set is closed" in capsys.readouterr().err and model.calls == 0


@pytest.mark.parametrize("change, args, message", [
    (None, ["--players", "a,c-cp30"], "no Practice-eval Player c-cp30"),
    (('[players.b]\ngenerator = "b"', '[players.b]\ngenerator = "b"\nkb = "daily-learned"'), [],
     "'b' is on the KB-off ladder"),
    (('[players.J-off]\ngenerator = "J"\n', ""), [], "the KB-off ladder needs Roster Player 'J-off'"),
])
def test_bad_players_are_refused(lab, capsys, change, args, message):
    if change:
        (lab / "roster.toml").write_text(ROSTER.replace(*change))
    with pytest.raises(SystemExit):
        run(lab, *args)
    assert message in capsys.readouterr().err


def test_the_eval_waits_for_the_recorded_set(tmp_path, capsys):
    (tmp_path / "roster.toml").write_text(ROSTER)
    with pytest.raises(SystemExit):
        run(tmp_path)
    assert "no pair set 'practice-eval'" in capsys.readouterr().err


def trial(lab, *args):
    (lab / "b-trial.toml").write_text('generator = "b"\n')
    return run_trial.main(["--config", str(lab / "roster.toml"), "--runs", str(lab / "runs"),
                           "--player", str(lab / "b-trial.toml"), *args],
                          openrouter_transport=httpx.MockTransport(ScriptedModel(["note", "write"])),
                          jev_transport=httpx.MockTransport(ScriptedJev()),
                          environment=lambda budget: fake(None, budget))


def test_once_closed_an_audit_trial_plays_practice_eval_pairs(lab):
    checkpoints(lab)
    assert run(lab) == 0
    assert trial(lab, "--games", "practice-eval:2..2", "--audit-eval", "--purpose", "overfitting check") == 0

    [run_dir] = (lab / "runs" / "trials" / "b-trial").iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["trial"] is True and manifest["audit"] is True
    [trace] = run_dir.glob("*/trace.jsonl")
    start = read_trace(trace)[0]
    assert (start["pair_set"], start["pair_n"], start["audit"]) == ("practice-eval", 2, True)
    [row] = [x for x in (lab / "runs" / "audits.md").read_text().splitlines() if "overfitting check" in x]
    assert "--audit-eval (practice-eval:2..2)" in row


def test_audit_eval_plays_only_practice_eval_pairs(lab, capsys):
    checkpoints(lab)
    assert run(lab) == 0
    with pytest.raises(SystemExit):
        trial(lab, "--games", "practice:1", "--audit-eval", "--purpose", "overfitting check")
    assert "--audit-eval plays Practice-eval pairs" in capsys.readouterr().err
