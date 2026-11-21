"""run-trial: a Trial Agent plays Practice Games (or an audited Daily) on the Fake, outside the Roster."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from linxicon_agent.env.environment import FakeEnvironment
from linxicon_agent.jev.fit import map_path
from linxicon_agent.runner.record_daily import DailyPair
from linxicon_agent.runner.run_trial import main
from linxicon_agent.trace.trace import read_trace
from tests.test_run_daily import SCORES


def twenty_writing(budget):
    return FakeEnvironment("twenty", "writing", SCORES, budget=budget)


class ScriptedModel:
    """A stand-in for OpenRouter: proposes the first scripted word not yet on the Board or Refused,
    padded with a Board word (filtered out) for the generators that propose 10. Out of words, it
    proposes only Board words, so the turn ends in CandidateExhausted."""

    def __init__(self, words, cost=0.001):
        self.words, self.cost = words, cost
        self.calls = 0
        self.states = []

    def __call__(self, request):
        self.calls += 1
        body = json.loads(request.content)
        state = json.loads(body["messages"][1]["content"].split("\n")[0])  # a regeneration appends feedback
        self.states.append(state)
        word = next((w for w in self.words if w not in state["dont_repeat"]), state["dont_repeat"][0])
        props = body["response_format"]["json_schema"]["schema"]["properties"]
        extra = {"p_start": 0.9, "p_target": 0.9} if "p_start" in props["candidates"]["items"]["properties"] else {}
        output = {"candidates": [{"word": word, "intended_links": [], **extra}]
                  + [{"word": state["dont_repeat"][0], "intended_links": [], **extra}]
                  * (props["candidates"]["minItems"] - 1)}
        if "pick" in props:
            output["pick"] = word
        return httpx.Response(200, json={
            "id": f"gen-{self.calls}", "model": "anthropic/claude-haiku-5.5",
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(output)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": self.cost},
        })


class ScriptedJev:
    """Answers like the Decisions API: p 0.9 for every pair."""

    def __init__(self):
        self.requests = []

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        return httpx.Response(200, json={
            "id": f"gen-dec-{len(self.requests)}", "model": "typesafe/jev-1.14-20261014",
            "answers": {q: {"type": "noul", "noul": 0.9} for q in body["questions"]},
            "usage": {"input_tokens": 2000, "output_tokens": 20, "cost": 0.0001},
        })


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")


ROSTER = """
model = "anthropic/claude-haiku-5.5"
rate = 2.5

[spend]
cap_usd = 25.0
reserve_usd = 0.001
trial_cap_usd = {trial_cap}

[players.a]
generator = "a"

[players.J-daily]
generator = "J"
kb = "daily-learned"
"""


@pytest.fixture
def lab(tmp_path):
    """A working directory with a Roster config and a Trial Agent config."""
    (tmp_path / "roster.toml").write_text(ROSTER.format(trial_cap=5.0))
    (tmp_path / "b-trial.toml").write_text('generator = "b"\n')
    return tmp_path


TODAY = DailyPair(date="2026-11-18", game_id=1010, tl="twenty", br="writing", similarity=0.32,
                  recorded_at="2026-11-18T00:01:00Z")


def run(lab, *args, model=None, jev=None, env=twenty_writing):
    model = model or ScriptedModel(["note", "write"])
    return main(["--config", str(lab / "roster.toml"), "--runs", str(lab / "runs"), *args],
                openrouter_transport=httpx.MockTransport(model),
                jev_transport=httpx.MockTransport(jev or ScriptedJev()), environment=env, daily_pair=lambda: TODAY)


def trial_runs(lab, name):
    """Every run directory of one Trial Agent."""
    return sorted(p for p in (lab / "runs" / "trials" / name).iterdir() if p.is_dir())


def ledger(lab):
    return [json.loads(line) for line in (lab / "runs" / "ledger.jsonl").read_text().splitlines()]


def test_a_trial_plays_practice_games_tagged_trial(lab):
    model = ScriptedModel(["note", "write"])
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:2", model=model) == 0

    [run_dir] = trial_runs(lab, "b-trial")
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["trial"] is True and manifest["audit"] is False
    assert manifest["player"] == "b-trial" and manifest["generator"] == "b"
    games = sorted(run_dir.glob("*/trace.jsonl"))
    assert len(games) == 2
    for path in games:
        events = read_trace(path)
        assert events[0]["event"] == "game_start" and events[0]["trial"] is True
        assert events[0]["game"]["type"] == "practice"
        assert events[-1]["event"] == "game_end" and events[-1]["status"] == "won"
    lines = ledger(lab)
    assert len(lines) == model.calls == 4
    assert all(x["trial"] is True and x["player"] == "b-trial" for x in lines)



class RequestLog(ScriptedModel):
    """A ScriptedModel that also keeps each request's model and reasoning setting."""

    def __init__(self, words):
        super().__init__(words)
        self.sent = []

    def __call__(self, request):
        body = json.loads(request.content)
        self.sent.append((body["model"], json.dumps(body["reasoning"])))
        return super().__call__(request)


def test_a_trial_agent_can_name_its_own_model_and_reasoning_effort(lab):
    (lab / "sonnet-a.toml").write_text('fork = "a"\nmodel = "anthropic/claude-sonnet-5.5"\nreasoning_effort = "low"\n')
    model = RequestLog(["note", "write"])
    assert run(lab, "--player", str(lab / "sonnet-a.toml"), "--games", "practice:1", model=model) == 0
    assert set(model.sent) == {("anthropic/claude-sonnet-5.5", '{"effort": "low"}')}
    [run_dir] = trial_runs(lab, "sonnet-a")
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["model"] == "anthropic/claude-sonnet-5.5" and manifest["reasoning_effort"] == "low"


def test_without_its_own_model_a_trial_agent_plays_the_roster_model_with_reasoning_off(lab):
    model = RequestLog(["note", "write"])
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:1", model=model) == 0
    assert set(model.sent) == {("anthropic/claude-haiku-5.5", '{"enabled": false}')}
    [run_dir] = trial_runs(lab, "b-trial")
    assert "model" not in json.loads((run_dir / "manifest.json").read_text())


@pytest.mark.parametrize("setting, message", [
    ('model = ""', "model must be an OpenRouter model id"),
    ("model = 5", "model must be an OpenRouter model id"),
    ('reasoning_effort = "none"', "reasoning_effort must be low, medium or high"),
    ('reasoning = "low"', "unknown Player settings: reasoning"),
])
def test_a_bad_model_or_reasoning_setting_is_refused(lab, capsys, setting, message):
    (lab / "b-trial.toml").write_text(f'generator = "b"\n{setting}\n')
    assert message in refused(lab, capsys, "--games", "practice:1")


def roster_kb(lab, lines):
    """J-daily's Knowledge Base file in the Roster's place, from (kind, fields, Daily game id, day) tuples."""
    path = lab / "runs" / "kb" / "J-daily.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({"kind": kind, **fields, "game": game, "type": "daily", "day": day}) + "\n"
                            for kind, fields, game, day in lines))
    return path


DAY_1 = [("game", {}, "daily-1008", "2026-11-16"),
         ("pair", {"a": "note", "b": "twenty", "score": 0.6, "linked": True}, "daily-1008", "2026-11-16")]


def test_forking_a_roster_agent_copies_its_kb_and_never_writes_the_roster_file(lab):
    roster = roster_kb(lab, DAY_1)
    before = roster.read_bytes()
    (lab / "J-fork.toml").write_text('fork = "J-daily"\ntau = 0.2\n')
    model, jev = ScriptedModel(["note", "write"]), ScriptedJev()
    assert run(lab, "--player", str(lab / "J-fork.toml"), "--games", "practice:2", "--kb", f"fork:{roster}",
               model=model, jev=jev) == 0

    assert roster.read_bytes() == before
    [run_dir] = trial_runs(lab, "J-fork")
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert (manifest["forked_from"], manifest["generator"], manifest["tau"]) == ("J-daily", "J", 0.2)
    assert manifest["kb"] == f"fork:{roster}"
    assert manifest["calibration_sha256"] == hashlib.sha256(map_path().read_bytes()).hexdigest()

    fork = (run_dir / "kb.jsonl").read_bytes()
    assert fork.startswith(before)
    assert [json.loads(x)["kind"] for x in fork.splitlines()].count("game") == 3  # the Roster's and both trial Games
    assert model.states[0]["knowledge_base"]["known_partners"] == {"twenty": ["note"]}
    assert any(s["knowledge_base"]["known_partners"].get("writing") == ["write"] for s in model.states)  # game 1's
    assert jev.requests and not any(r["state"]["board_word"] == "twenty" and "note" in r["state"]["candidates"]
                                    for r in jev.requests)  # the KB's Pair Score overrides Jev

DAY_2 = [("game", {}, "daily-1009", "2026-11-17"),
         ("pair", {"a": "pen", "b": "twenty", "score": 0.5, "linked": True}, "daily-1009", "2026-11-17")]


def test_a_read_only_view_as_of_a_day_hides_later_dailies_and_writes_nothing(lab):
    roster = roster_kb(lab, DAY_1 + DAY_2)
    before = roster.read_bytes()
    model = ScriptedModel(["note", "write"])
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:1",
               "--kb", f"ro:{roster}@2026-11-16", model=model) == 0

    assert roster.read_bytes() == before
    [run_dir] = trial_runs(lab, "b-trial")
    assert not (run_dir / "kb.jsonl").exists()
    assert model.states[0]["knowledge_base"]["known_partners"] == {"twenty": ["note"]}  # not day 2's pen


def test_a_fork_as_of_a_day_copies_only_what_stood_after_that_day(lab):
    roster = roster_kb(lab, DAY_1 + DAY_2)
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:1",
               "--kb", f"fork:{roster}@2026-11-16") == 0

    [run_dir] = trial_runs(lab, "b-trial")
    games = [x["game"] for x in map(json.loads, (run_dir / "kb.jsonl").read_text().splitlines()) if x["kind"] == "game"]
    assert games[0] == "daily-1008" and "daily-1009" not in games and len(games) == 2


def refused(lab, capsys, *args):
    """Run a trial that must be refused before it plays or spends anything; its error message."""
    model = ScriptedModel(["note", "write"])
    with pytest.raises(SystemExit):
        run(lab, "--player", str(lab / "b-trial.toml"), *args, model=model)
    assert model.calls == 0 and not (lab / "runs" / "trials").exists()
    return capsys.readouterr().err


def test_practice_eval_is_refused(lab, capsys):
    assert "Practice-eval is held out" in refused(lab, capsys, "--games", "practice-eval:1..5")


def test_audit_eval_is_refused_before_the_practice_eval_set_is_closed(lab, capsys):
    err = refused(lab, capsys, "--games", "practice-eval:1..5", "--audit-eval", "--purpose", "overfitting check")
    assert "Practice-eval Set is not closed" in err


def finish_day(lab, players, *, human_done):
    """Today's Daily as the Roster left it: `players` finished (a Trace with game_end), maybe --human-done."""
    day_dir = lab / "runs" / "daily" / "1010"
    for player in players:
        (day_dir / player).mkdir(parents=True)
        (day_dir / player / "trace.jsonl").write_text('{"event": "game_end", "status": "won"}\n')
    if human_done:
        (day_dir / "human_done").touch()


def test_allow_daily_is_refused_before_the_human_is_done(lab, capsys):
    finish_day(lab, ["a", "J-daily"], human_done=False)
    err = refused(lab, capsys, "--allow-daily", "--purpose", "reproduce a RulesMismatch")
    assert "--human-done" in err


def test_allow_daily_is_refused_until_every_roster_player_has_finished(lab, capsys):
    finish_day(lab, ["a"], human_done=True)
    err = refused(lab, capsys, "--allow-daily", "--purpose", "reproduce a RulesMismatch")
    assert "has not finished" in err and "J-daily" in err


def test_an_allowed_daily_audit_is_tagged_and_listed_in_the_audit_register(lab):
    finish_day(lab, ["a", "J-daily"], human_done=True)
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--allow-daily", "--purpose", "reproduce a RulesMismatch") == 0

    [run_dir] = trial_runs(lab, "b-trial")
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["trial"] is True and manifest["audit"] is True
    [trace] = run_dir.glob("*/trace.jsonl")
    start = read_trace(trace)[0]
    assert start["game"]["type"] == "daily" and start["audit"] is True and start["trial"] is True
    assert start["daily"] == 1010  # what un-hides it once Daily #1010 is human_done (viewer, compare, report)
    register = (lab / "runs" / "audits.md").read_text()
    [row] = [x for x in register.splitlines() if "reproduce a RulesMismatch" in x]
    stamp = run_dir.name  # the run's UTC start, YYYYMMDDTHHMMSSZ
    assert f"| {stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} |" in row and "--allow-daily" in row and "Daily #1010" in row
    assert f"trials/b-trial/{run_dir.name}" in row and "generator=b" in row


def test_trials_have_their_own_spend_cap_counting_only_trial_spend(lab):
    (lab / "roster.toml").write_text(ROSTER.format(trial_cap=0.0035))
    (lab / "runs").mkdir()
    (lab / "runs" / "ledger.jsonl").write_text(json.dumps({"run": "daily-1009", "player": "a", "cost_usd": 20.0}) + "\n")
    model = ScriptedModel(["note", "write"], cost=0.001)
    args = ["--player", str(lab / "b-trial.toml"), "--games", "practice:1"]
    assert run(lab, *args, model=model) == 0  # 2 calls: the Roster's $20 doesn't count
    assert run(lab, *args, model=model) != 0  # room for 1 more call under the trial cap
    assert model.calls == 3
    _, second = trial_runs(lab, "b-trial")  # each run its own directory, even within one second
    last = read_trace(next(second.glob("*/trace.jsonl")))[-1]
    assert last["event"] == "incident" and "spend cap" in last["error"]


def pair_set(lab, name, pairs):
    """A recorded pair set in the lab's runs directory (the Fake ignores its cookies)."""
    root = lab / "runs" / "pairs" / name
    for n in range(1, len(pairs) + 1):
        (root / f"{n:02d}").mkdir(parents=True)
    (root / "pairs.jsonl").write_text("".join(json.dumps({"n": n, "tl": tl, "br": br}) + "\n"
                                              for n, (tl, br) in enumerate(pairs, 1)))


def test_a_trial_replays_each_pair_of_a_set_repeat_times(lab):
    pair_set(lab, "pilot-repeat", [("twenty", "writing"), ("weapon", "desire")])
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "set:pilot-repeat", "--repeat", "2") == 0

    [run_dir] = trial_runs(lab, "b-trial")
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert (manifest["games"], manifest["repeat"]) == ("set:pilot-repeat", 2)
    starts = [read_trace(p)[0] for p in sorted(run_dir.glob("*/trace.jsonl"))]
    assert [(s["game"]["pair"], s["pair_set"], s["pair_n"], s["rep"]) for s in starts] == [
        (["twenty", "writing"], "pilot-repeat", 1, 1), (["twenty", "writing"], "pilot-repeat", 1, 2),
        (["weapon", "desire"], "pilot-repeat", 2, 1), (["weapon", "desire"], "pilot-repeat", 2, 2)]


def test_a_trial_plays_practice_train_pairs_i_to_j(lab):
    pair_set(lab, "practice-train", [("weapon", "desire"), ("twenty", "writing"), ("twenty", "writing"),
                                     ("weapon", "desire")])
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice-train:2..3") == 0

    [run_dir] = trial_runs(lab, "b-trial")
    starts = [read_trace(p)[0] for p in sorted(run_dir.glob("*/trace.jsonl"))]
    assert [(s["game"]["pair"], s["pair_set"], s["pair_n"]) for s in starts] == [
        (["twenty", "writing"], "practice-train", 2), (["twenty", "writing"], "practice-train", 3)]


@pytest.mark.parametrize("games, message", [
    ("set:nothing-here", "no pair set 'nothing-here'"),
    ("practice-train:1..5", "no pair set 'practice-train'"),
    ("set:practice-eval", "Practice-eval is held out"),
    ("set:practice-train", "practice-train:i..j"),
])
def test_set_games_are_refused_for_a_missing_or_held_out_set(lab, capsys, games, message):
    assert message in refused(lab, capsys, "--games", games)


@pytest.mark.parametrize("games", ["practice-train:3..2", "practice-train:0..2", "practice-train:2..3"])
def test_practice_train_pairs_out_of_range_are_refused(lab, capsys, games):
    pair_set(lab, "practice-train", [("weapon", "desire"), ("twenty", "writing")])
    assert "pairs i to j of the Practice-train Set, 1..2" in refused(lab, capsys, "--games", games)


@pytest.mark.parametrize("games", [["--games", "practice:2"], ["--allow-daily", "--purpose", "variance on the Daily"]])
def test_repeat_needs_a_pair_set(lab, capsys, games):
    assert "--repeat replays a pair set" in refused(lab, capsys, *games, "--repeat", "3")


def test_a_practice_trial_never_sees_todays_daily_lines(lab):
    today = datetime.now(UTC).date().isoformat()
    roster = roster_kb(lab, DAY_1 + [("game", {}, "daily-1010", today),
                                     ("pair", {"a": "pen", "b": "twenty", "score": 0.5, "linked": True}, "daily-1010",
                                      today)])
    model = ScriptedModel(["note", "write"])
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:1", "--kb", f"ro:{roster}",
               model=model) == 0
    assert model.states[0]["knowledge_base"]["known_partners"] == {"twenty": ["note"]}  # results may still be hidden


def test_a_roster_config_without_a_trial_cap_is_refused(lab, capsys):
    (lab / "roster.toml").write_text(ROSTER.format(trial_cap=5.0).replace("trial_cap_usd = 5.0\n", ""))
    assert "trial_cap_usd" in refused(lab, capsys, "--games", "practice:1")


TRIALS = Path(__file__).parents[1] / "trials"


@pytest.mark.parametrize("name, fork, nudged", [
    ("nudge-c", "c-off", True), ("nudge-J", "J-off", True),
    ("nudge-c-baseline", "c-off", False), ("nudge-J-baseline", "J-off", False),
])
def test_the_nudge_trial_agents_fork_the_kb_off_players_with_and_without_the_nudge(lab, name, fork, nudged):
    roster = lab / "roster.toml"
    roster.write_text(roster.read_text() + '\n[players.c-off]\ngenerator = "c"\n\n[players.J-off]\ngenerator = "J"\n')
    model = ScriptedModel(["fog", "mist", "yak", "note", "write"])  # fog, mist and yak form no Link
    assert run(lab, "--player", str(TRIALS / f"{name}.toml"), "--games", "practice:1", model=model) == 0

    [run_dir] = trial_runs(lab, name)
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["forked_from"] == fork
    assert manifest.get("nudge", "absent") == ("generic-verbs" if nudged else "absent")
    turns = [e for e in read_trace(next(run_dir.glob("*/trace.jsonl"))) if e["event"] == "turn"]
    stuck = [False, False, True, False, False]  # turn 3 is a Stuck turn, after fog and mist
    assert [t.get("nudge", "absent") for t in turns] == (stuck if nudged else ["absent"] * 5)
    assert ["tip" in s for s in model.states] == (stuck if nudged else [False] * 5)


@pytest.mark.parametrize("setting, message", [
    ('nuge = "generic-verbs"', "unknown Player settings: nuge"),
    ('nudge = "generic-verb"', "nudge must be generic-verbs, not 'generic-verb'"),
    ("nudge = true", "nudge must be generic-verbs, not True"),
    ('nudge = ["generic-verbs"]', "nudge must be generic-verbs, not ['generic-verbs']"),
])
def test_a_misspelt_or_mistyped_nudge_is_refused(lab, capsys, setting, message):
    (lab / "b-trial.toml").write_text(f'generator = "b"\n{setting}\n')
    assert message in refused(lab, capsys, "--games", "practice:1")


# Lessons (docs/lessons-trial.md): --lessons learn writes a book after each Game; ro:<path>[@n] plays a frozen one.

class LessonsModel(ScriptedModel):
    """ScriptedModel, and the lesson writer: each writer call ADDs the next scripted rule."""

    def __init__(self, words, rules=("Synonyms link reliably", "Verbs with many senses link widely")):
        super().__init__(words)
        self.rules, self.writer_requests, self.player_requests = list(rules), [], []

    def __call__(self, request):
        body = json.loads(request.content)
        if body["response_format"]["json_schema"]["name"] != "lesson_ops":
            self.player_requests.append(body)
            return super().__call__(request)
        self.calls += 1
        self.writer_requests.append(body)
        rule = self.rules.pop(0)
        ops = {"ops": [{"op": "ADD", "id": "", "rule": rule, "examples": [], "replaces": ""}]}
        return httpx.Response(200, json={
            "id": f"gen-w{self.calls}", "model": body["model"],
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(ops)}}],
            "usage": {"prompt_tokens": 500, "completion_tokens": 80, "cost": 0.002}})


def book_lines(run_dir):
    return [json.loads(x) for x in (run_dir / "lessons.jsonl").read_text().splitlines()]


def test_learning_writes_a_book_line_after_each_game_and_the_next_game_plays_with_it(lab):
    model = LessonsModel(["note", "write"])
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:2", "--lessons", "learn",
               model=model) == 0

    [run_dir] = trial_runs(lab, "b-trial")
    lines = book_lines(run_dir)
    assert [x["n"] for x in lines] == [1, 2]
    assert [x["game"] for x in lines] == [f"trial-b-trial-{run_dir.name}/01", f"trial-b-trial-{run_dir.name}/02"]
    assert [[y["rule"] for y in x["lessons"]] for x in lines] == [
        ["Synonyms link reliably"], ["Synonyms link reliably", "Verbs with many senses link widely"]]
    # Game 1 plays with no lessons (the baseline's prompt); game 2 with game 1's book.
    systems = [r["messages"][0]["content"] for r in model.player_requests]
    assert "Lessons" not in systems[0] and "Lessons" not in systems[1]
    assert all("- Synonyms link reliably" in s for s in systems[2:])
    turns = [[t["lessons"] for t in read_trace(p) if t["event"] == "turn"]
             for p in sorted(run_dir.glob("*/trace.jsonl"))]
    assert turns == [[[], []], [["L1"], ["L1"]]]
    # The writer reads the Game it learns from; its calls are in the ledger, tagged.
    assert json.loads(model.writer_requests[0]["messages"][1]["content"])["game"]["result"] == "won"
    writer_lines = [x for x in ledger(lab) if x.get("call") == "lessons"]
    assert len(writer_lines) == 2 and all(x["trial"] and x["player"] == "b-trial" for x in writer_lines)
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["lessons"] == "learn" and manifest["lessons_writer"] == "anthropic/claude-haiku-5.5"


def test_the_trial_cap_reached_by_a_writer_call_stops_the_run(lab, capsys):
    (lab / "roster.toml").write_text(ROSTER.format(trial_cap=0.0025))  # game 1 fits; its writer call does not
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:2", "--lessons", "learn",
               model=LessonsModel(["note", "write"])) == 1
    assert "the lessons writer failed: spend cap" in capsys.readouterr().err


def test_the_writer_can_be_another_model_at_its_own_reasoning_effort(lab):
    (lab / "b-trial.toml").write_text('generator = "b"\nlessons_writer = "anthropic/claude-sonnet-5.5"\n'
                                      'lessons_writer_effort = "low"\n')
    model = LessonsModel(["note", "write"])
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:1", "--lessons", "learn",
               model=model) == 0
    [writer] = model.writer_requests
    assert writer["model"] == "anthropic/claude-sonnet-5.5" and writer["reasoning"] == {"effort": "low"}
    assert {r["model"] for r in model.player_requests} == {"anthropic/claude-haiku-5.5"}
    assert all(r["reasoning"] == {"enabled": False} for r in model.player_requests)


def test_a_read_only_book_is_frozen_as_of_a_game_and_nothing_is_written(lab):
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:2", "--lessons", "learn",
               model=LessonsModel(["note", "write"])) == 0
    [trained] = trial_runs(lab, "b-trial")
    (lab / "eval.toml").write_text('generator = "b"\n')
    model = LessonsModel(["note", "write"])
    assert run(lab, "--player", str(lab / "eval.toml"), "--games", "practice:2",
               "--lessons", f"ro:{trained / 'lessons.jsonl'}@1", model=model) == 0

    [run_dir] = trial_runs(lab, "eval")
    assert not (run_dir / "lessons.jsonl").exists() and model.writer_requests == []
    assert all("- Synonyms link reliably" in r["messages"][0]["content"]
               and "Verbs with many senses" not in r["messages"][0]["content"] for r in model.player_requests)
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["lessons"] == f"ro:{trained / 'lessons.jsonl'}@1"
    assert [x["rule"] for x in manifest["lessons_book"]] == ["Synonyms link reliably"]
    assert len(manifest["lessons_sha256"]) == 64


def test_without_lessons_a_trial_agents_prompts_and_turns_are_unchanged(lab):
    model = LessonsModel(["note", "write"])
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:1", model=model) == 0
    [run_dir] = trial_runs(lab, "b-trial")
    assert model.writer_requests == [] and not (run_dir / "lessons.jsonl").exists()
    assert all("lessons" not in t for t in read_trace(next(run_dir.glob("*/trace.jsonl"))))
    assert json.loads((run_dir / "manifest.json").read_text())["lessons"] == "none"


@pytest.mark.parametrize("args, toml, message", [
    (["--lessons", "learn:x"], 'generator = "b"\n', "--lessons must be none, learn or ro:<path>[@n]"),
    (["--lessons", "ro:nowhere.jsonl"], 'generator = "b"\n', "no Lessons at nowhere.jsonl"),
    ([], 'generator = "b"\nlessons_writer = "anthropic/claude-sonnet-5.5"\n',
     "lessons_writer needs --lessons learn or ro:<path>"),
    (["--lessons", "learn"], 'generator = "b"\nlessons_writer = ""\n',
     "lessons_writer must be an OpenRouter model id"),
    (["--lessons", "learn"], 'generator = "b"\nlessons_writer_effort = "huge"\n',
     "lessons_writer_effort must be low, medium or high"),
])
def test_bad_lessons_options_are_refused(lab, capsys, args, toml, message):
    (lab / "b-trial.toml").write_text(toml)
    assert message in refused(lab, capsys, "--games", "practice:1", *args)


def test_a_failed_writer_call_stops_the_run(lab, capsys):
    class Broke(LessonsModel):
        def __call__(self, request):
            if json.loads(request.content)["response_format"]["json_schema"]["name"] == "lesson_ops":
                return httpx.Response(402, json={"error": "Payment Required"})
            return super().__call__(request)
    assert run(lab, "--player", str(lab / "b-trial.toml"), "--games", "practice:2", "--lessons", "learn",
               model=Broke(["note", "write"])) == 1
    assert "lessons" in capsys.readouterr().err
    [run_dir] = trial_runs(lab, "b-trial")
    assert not (run_dir / "lessons.jsonl").exists() and not (run_dir / "02").exists()


@pytest.mark.parametrize("name, fork, writer, lessons", [
    ("lessons-b-haiku", "b", "anthropic/claude-haiku-5.5", "learn"),
    ("lessons-b-sonnet", "b", "anthropic/claude-sonnet-5.5", "learn"),
    ("lessons-J-haiku", "J-off", "anthropic/claude-haiku-5.5", "learn"),
    ("lessons-b-off", "b", None, "none"),
    ("lessons-J-off", "J-off", None, "none"),
])
def test_the_lessons_trial_agents_train_with_their_writer_or_play_without_lessons(lab, name, fork, writer,
                                                                                 lessons):
    roster = lab / "roster.toml"
    roster.write_text(roster.read_text() + '\n[players.b]\ngenerator = "b"\n\n[players.J-off]\ngenerator = "J"\n')
    model = LessonsModel(["note", "write"])
    assert run(lab, "--player", str(TRIALS / f"{name}.toml"), "--games", "practice:1", "--lessons", lessons,
               model=model) == 0
    [run_dir] = trial_runs(lab, name)
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["forked_from"] == fork and manifest.get("lessons_writer") == writer
    assert [r["model"] for r in model.writer_requests] == ([writer] if writer else [])
