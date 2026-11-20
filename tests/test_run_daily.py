"""run-daily: every agent Player on one Game, through the dry run on the Fake."""

import json

import httpx
import pytest

from linxicon_agent.env.environment import FakeEnvironment
from linxicon_agent.runner.run_daily import main
from linxicon_agent.trace.trace import read_trace

SCORES = {  # twenty/writing, recorded Pair Scores: note then write wins
    ("note", "twenty"): 0.6,
    ("note", "writing"): 0.3235520246102299,
    ("write", "writing"): 0.7657854989291563,
    ("write", "note"): 0.4400633080777432,
}


def twenty_writing(budget):
    return FakeEnvironment("twenty", "writing", SCORES, budget=budget)


class ScriptedModel:
    """A stand-in for OpenRouter: proposes the first scripted word not yet on the Board or Refused."""

    def __init__(self, words, cost=0.001):
        self.words, self.cost = words, cost
        self.calls = 0

    def __call__(self, request):
        self.calls += 1
        body = json.loads(request.content)
        state = json.loads(body["messages"][-1]["content"].split("\n")[0])
        word = next(w for w in self.words if w not in state["dont_repeat"])
        props = body["response_format"]["json_schema"]["schema"]["properties"]
        count = props["candidates"]["minItems"]
        output = {"candidates": [{"word": word, "intended_links": []}]
                  + [{"word": state["dont_repeat"][0], "intended_links": []}] * (count - 1)}
        if "pick" in props:
            output["pick"] = word
        return httpx.Response(200, json={
            "id": f"gen-{self.calls}", "model": "anthropic/claude-haiku-5.5",
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(output)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": self.cost},
        })


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")


def write_config(tmp_path, *, cap_usd=1.0, players=("a", "b")):
    path = tmp_path / "roster.toml"
    path.write_text(f"""
model = "anthropic/claude-haiku-5.5"
rate = 2.5

[spend]
cap_usd = {cap_usd}
reserve_usd = 0.001
""" + "".join(f'\n[players.{p}]\ngenerator = "{p}"\n' for p in players))
    return path


def run(tmp_path, model, *args, config=None):
    config = config or write_config(tmp_path)
    return main(["--dry-run", "--config", str(config), "--runs", str(tmp_path / "runs"), *args],
                openrouter_transport=httpx.MockTransport(model), fake_env=twenty_writing)


def traces(tmp_path):
    return {p.parent.name: read_trace(p) for p in (tmp_path / "runs" / "dry-run").glob("*/*/trace.jsonl")}


def test_dry_run_plays_every_configured_player_on_the_fake(tmp_path):
    assert run(tmp_path, ScriptedModel(["note", "write"])) == 0
    games = traces(tmp_path)
    assert sorted(games) == ["a", "b"]
    for events in games.values():
        assert events[0]["event"] == "game_start"
        assert events[-1]["event"] == "game_end"
        assert events[-1]["chain"] == ["twenty", "note", "write", "writing"]


def ledger(tmp_path):
    return [json.loads(line) for line in (tmp_path / "runs" / "ledger.jsonl").read_text().splitlines()]


def test_the_ledger_has_one_line_per_openrouter_call(tmp_path):
    model = ScriptedModel(["note", "write"], cost=0.002)
    assert run(tmp_path, model) == 0
    lines = ledger(tmp_path)
    assert len(lines) == model.calls == 4
    assert sorted(x["player"] for x in lines) == ["a", "a", "b", "b"]
    assert {x["cost_usd"] for x in lines} == {0.002}
    assert all(x["run"] == lines[0]["run"] and x["run"].startswith("dry-run") for x in lines)


def test_the_spend_guard_stops_a_run_before_it_passes_its_cap(tmp_path):
    model = ScriptedModel(["note", "write"], cost=0.001)
    config = write_config(tmp_path, cap_usd=0.0015)  # room for one call
    assert run(tmp_path, model, config=config) != 0
    assert model.calls == 1 and len(ledger(tmp_path)) == 1
    for events in traces(tmp_path).values():
        assert events[-1]["event"] == "incident"
        assert "spend cap" in events[-1]["error"]


def test_the_cap_counts_spend_from_earlier_runs(tmp_path):
    model = ScriptedModel(["note", "write"], cost=0.001)
    assert run(tmp_path, model, config=write_config(tmp_path, cap_usd=0.0045)) == 0  # 4 calls
    (tmp_path / "runs" / "dry-run").rename(tmp_path / "earlier")
    assert run(tmp_path, model, config=write_config(tmp_path, cap_usd=0.0045)) != 0
    assert model.calls == 4


def test_a_player_stopped_mid_game_resumes_from_its_trace(tmp_path):
    model = ScriptedModel(["note", "write"], cost=0.001)
    run(tmp_path, model, config=write_config(tmp_path, cap_usd=0.0015))  # one Player places one word
    assert run(tmp_path, model, config=write_config(tmp_path, cap_usd=1.0)) == 0
    assert model.calls == 4  # nothing played twice
    for events in traces(tmp_path).values():
        assert [e["event"] for e in events].count("game_start") == 1
        assert any(e["event"] == "incident" and e["error"] == "resumed" for e in events)
        placed = [e["word"] for e in events if e["event"] == "placement"]
        assert placed == ["note", "write"]
        assert events[-1]["event"] == "game_end" and events[-1]["status"] == "won"


def test_a_player_that_finished_is_skipped(tmp_path):
    model = ScriptedModel(["note", "write"])
    assert run(tmp_path, model) == 0
    before = traces(tmp_path)
    assert run(tmp_path, model) == 0
    assert model.calls == 4
    assert traces(tmp_path) == before


def test_agent_results_stay_hidden_until_the_human_is_done(tmp_path, capsys):
    assert run(tmp_path, ScriptedModel(["note", "write"])) == 0
    out = capsys.readouterr().out
    assert "2/2 Players finished" in out
    assert "won" not in out and "note" not in out

    assert run(tmp_path, ScriptedModel(["note", "write"]), "--human-done") == 0
    out = capsys.readouterr().out
    assert "a: won in 2 Placements" in out and "b: won in 2 Placements" in out

    assert run(tmp_path, ScriptedModel(["note", "write"])) == 0  # the day stays unlocked
    assert "a: won in 2 Placements" in capsys.readouterr().out


PRACTICE_KB_PLAYERS = """
[players.a]
generator = "a"

[players.c-practice]
generator = "c"
kb = "practice-frozen"

[players.c-practice-daily]
generator = "c"
kb = "practice-daily"
"""


def run_practice_kb(tmp_path, model, *args):
    config = write_config(tmp_path, players=())
    config.write_text(config.read_text() + PRACTICE_KB_PLAYERS)
    return run(tmp_path, model, *args, config=config)


def test_practice_kb_players_wait_for_warm_up_checkpoint_25(tmp_path, capsys):
    from tests.test_run_trial import ScriptedModel as CandidateModel  # (c) asks for p_start/p_target

    assert run_practice_kb(tmp_path, CandidateModel(["note", "write"])) == 0

    assert sorted(traces(tmp_path)) == ["a"]
    out = capsys.readouterr().out
    assert "c-practice, c-practice-daily: waiting for Warm-up Checkpoint 25" in out
    assert "1/1 Players finished" in out


def test_with_checkpoint_25_practice_frozen_reads_it_and_practice_daily_forks_it(tmp_path):
    from tests.test_run_trial import ScriptedModel as CandidateModel

    checkpoint = tmp_path / "runs" / "practice-train" / "c" / "checkpoints" / "25.jsonl"
    checkpoint.parent.mkdir(parents=True)
    lines = [{"kind": "game"}, {"kind": "pair", "a": "note", "b": "twenty", "score": 0.6, "linked": True}]
    checkpoint.write_text("".join(json.dumps({**x, "game": "practice-train/c/001", "type": "practice",
                                              "day": "2026-11-19"}) + "\n" for x in lines))
    frozen = checkpoint.read_text()
    model = CandidateModel(["note", "write"])

    assert run_practice_kb(tmp_path, model) == 0

    assert sorted(traces(tmp_path)) == ["a", "c-practice", "c-practice-daily"]
    hints = [s["knowledge_base"]["known_partners"] for s in model.states if "knowledge_base" in s]
    assert hints.count({"twenty": ["note"]}) == 2  # each Practice-KB Player's first turn
    assert checkpoint.read_text() == frozen  # frozen: never written
    [kb_dir] = (tmp_path / "runs" / "dry-run").glob("*/kb")
    assert sorted(p.name for p in kb_dir.iterdir()) == ["c-practice-daily.jsonl"]
    forked = (kb_dir / "c-practice-daily.jsonl").read_text()
    assert forked.startswith(frozen) and len(forked.splitlines()) > len(lines)


def test_a_daily_stopped_by_candidate_exhausted_is_finished_unsolved_and_never_resumed(tmp_path, capsys):
    from tests.test_run_trial import ScriptedModel as CandidateModel  # out of words: only Board words

    config = write_config(tmp_path, players=())
    config.write_text(config.read_text() + '\n[players.a]\ngenerator = "a"\nkb = "daily-learned"\n')
    assert run(tmp_path, CandidateModel([]), config=config) == 0

    out, err = capsys.readouterr()
    assert "1/1 Players finished" in out and "Candidate" not in out + err  # still hidden
    assert traces(tmp_path)["a"][-1]["error_type"] == "CandidateExhausted"
    [kb] = (tmp_path / "runs" / "dry-run").glob("*/kb/a.jsonl")
    assert [json.loads(x)["kind"] for x in kb.read_text().splitlines()] == ["game"]  # written, like a lost Game

    model = CandidateModel(["note", "write"])
    assert run(tmp_path, model, "--human-done", config=config) == 0
    assert model.calls == 0  # never resumed: that would be a second attempt
    assert "a: stopped (CandidateExhausted) in 0 Placements" in capsys.readouterr().out


def test_a_roster_player_with_lessons_settings_is_refused(tmp_path, capsys):
    config = write_config(tmp_path, players=())
    config.write_text(config.read_text()
                      + '\n[players.a]\ngenerator = "a"\nlessons_writer = "anthropic/claude-sonnet-5.5"\n')
    with pytest.raises(SystemExit):
        run(tmp_path, ScriptedModel(["note"]), config=config)
    assert "a: Lessons are trial-only (run-trial --lessons)" in capsys.readouterr().err
