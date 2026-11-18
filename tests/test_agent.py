"""Baseline Players through the Environment, OpenRouter HTTP and Trace seams."""

import json

import httpx
import pytest

from linxicon_agent.agent.loop import MAX_BATCHES, Agent, CandidateExhausted, play_game
from linxicon_agent.agent.openrouter import OpenRouterClient, OpenRouterError
from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.trace.trace import TraceWriter, read_trace


class RecordedModel:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.requests = []

    def __call__(self, request):
        self.requests.append(json.loads(request.content))
        output = self.outputs.pop(0)
        return httpx.Response(200, json={
            "id": f"gen-{len(self.requests)}", "model": "anthropic/claude-haiku-5.5",
            "choices": [{"finish_reason": "stop", "message": {
                "content": output if isinstance(output, str) else json.dumps(output),
            }}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.00002},
        })

    def client(self):
        return OpenRouterClient(api_key="test-key", transport=httpx.MockTransport(self))


def candidate(word, *links):
    return {"word": word, "intended_links": list(links)}


def test_generator_a_finishes_a_game_and_records_each_turn(tmp_path):
    model = RecordedModel(
        {"candidates": [candidate("note", "twenty")]},
        {"candidates": [candidate("write", "note", "writing")]},
    )
    env = FakeEnvironment("twenty", "writing", {
        ("note", "twenty"): 0.6,
        ("note", "writing"): 0.3235520246102299,
        ("write", "writing"): 0.7657854989291563,
        ("write", "note"): 0.4400633080777432,
    })
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="a", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(client, generator="a"), trace)
    assert result.status == "won"
    assert result.chain == ("twenty", "note", "write", "writing")
    events = read_trace(path)
    assert [e["event"] for e in events] == [
        "game_start", "turn", "placement", "turn", "placement", "game_end",
    ]
    turns = [e for e in events if e["event"] == "turn"]
    assert [t["selected"] for t in turns] == ["note", "write"]
    assert turns[1]["anchor"] == {"start": "note", "target": "writing", "score": 0.3235520246102299}
    assert turns[0]["llm"]["prompt_tokens"] == 100
    assert turns[0]["llm"]["completion_tokens"] == 20
    assert turns[0]["llm"]["cost_usd"] == 0.00002
    assert turns[0]["llm"]["latency_ms"] >= 0
    assert turns[0]["candidates"][0]["intended_links"] == ["twenty"]
    request = model.requests[0]
    assert request["model"] == "anthropic/claude-haiku-5.5"
    assert request["reasoning"] == {"enabled": False}
    assert request["provider"]["require_parameters"] is True
    assert request["response_format"]["type"] == "json_schema"
    assert request["response_format"]["json_schema"]["strict"] is True
    assert "temperature" not in request  # no Haiku 5.5 endpoint accepts it
    assert turns[0]["llm"]["temperature"] == "model default"


def test_generator_b_places_its_own_pick_without_topping_up_filtered_candidates(tmp_path):
    model = RecordedModel({"candidates": [
        candidate("twenty"), candidate("x"), candidate("bad-word"), candidate("café"),
        candidate("123"), candidate("abcdefghijklmnop"), candidate("writing"),
        candidate(" NOTE ", "twenty", "writing"), candidate("note"), candidate("reason"),
    ], "pick": " NOTE "})
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.8, ("note", "writing"): 0.7})
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="b", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(client, generator="b"), trace)
    assert result.status == "won" and result.placements_used == 1
    assert len(model.requests) == 1
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["selected"] == "note"
    assert [c["filter_reason"] for c in turn["candidates"]] == [
        "on_board", "format", "format", "format", "format", "format", "on_board", None, "duplicate", None,
    ]


def test_empty_first_batch_regenerates_once_and_accounts_for_both_calls(tmp_path):
    model = RecordedModel({"candidates": [candidate(" TWENTY ")]},
                          {"candidates": [candidate("note", "twenty", "writing")]})
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.8, ("note", "writing"): 0.7})
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="a", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(client, generator="a"), trace)
    assert result.status == "won" and result.placements_used == 1
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["regenerated"] is True
    assert [c["word"] for c in turn["candidates"]] == ["twenty", "note"]
    assert turn["llm"]["prompt_tokens"] == 200
    assert turn["llm"]["completion_tokens"] == 40
    assert turn["llm"]["cost_usd"] == 0.00004
    assert all("temperature" not in r for r in model.requests)
    assert "on_board" in model.requests[1]["messages"][-1]["content"]


def test_anchor_switches_after_two_unlinked_turns_and_prompt_uses_current_sides(tmp_path):
    model = RecordedModel(*({"candidates": [candidate(w)]} for w in ["ant", "dog", "fog", "mist", "yak"]))
    env = FakeEnvironment("sun", "tea", {
        ("ant", "sun"): 0.8, ("ant", "tea"): 0.2,
        ("dog", "tea"): 0.7, ("dog", "sun"): 0.1, ("dog", "ant"): 0.3,
        ("fog", "sun"): 0.39, ("mist", "dog"): 0.38,
        ("yak", "ant"): 0.9, ("yak", "dog"): 0.9,
    })
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="a", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(client, generator="a"), trace)
    assert result.status == "won"
    turns = [e for e in read_trace(path) if e["event"] == "turn"]
    assert [(t["anchor"]["start"], t["anchor"]["target"]) for t in turns] == [
        ("sun", "tea"), ("ant", "tea"), ("ant", "dog"), ("ant", "dog"), ("ant", "tea"),
    ]
    state = json.loads(model.requests[-1]["messages"][1]["content"].splitlines()[0])
    assert state["start_side"] == ["sun", "ant"]
    assert state["target_side"] == ["tea", "dog"]
    assert state["floating"] == ["fog", "mist"]
    assert state["near_misses"] == [
        {"word": "fog", "board_word": "sun", "score": 0.39},
        {"word": "mist", "board_word": "dog", "score": 0.38},
    ]
    assert state["placements_used"] == 4 and state["placements_left"] == 44
    assert state["dont_repeat"] == ["sun", "tea", "ant", "dog", "fog", "mist"]
    assert "knowledge_base" not in state


def test_filtering_precedence_after_a_refusal_and_kb_hook(tmp_path):
    def batch(words, pick):
        return {"candidates": [candidate(w) for w in words], "pick": pick}

    model = RecordedModel(
        batch(["qzx"] * 10, "qzx"),
        batch(["twenty", "x", "qzx", "banned", "banned", " NOTE ", "note", "reason", "writing", "bad-word"], "note"),
    )
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.8, ("note", "writing"): 0.7},
                          dictionary={"note"})
    path = tmp_path / "trace.jsonl"
    # Words invalid in the KB can overlap other filters: the earlier reason wins.
    with model.client() as client, TraceWriter(path, player="b", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(client, generator="b",
                           is_invalid=lambda w: w in {"twenty", "x", "banned"}), trace)
    assert result.status == "won" and result.placements_used == 2
    turns = [e for e in read_trace(path) if e["event"] == "turn"]
    assert [c["filter_reason"] for c in turns[1]["candidates"]] == [
        "on_board", "format", "refused", "kb_invalid", "kb_invalid", None, "duplicate", None, "on_board", "format",
    ]
    assert "qzx" in json.loads(model.requests[1]["messages"][1]["content"].splitlines()[0])["dont_repeat"]


def test_generator_b_falls_back_to_first_survivor_if_its_pick_was_filtered(tmp_path):
    model = RecordedModel({"candidates": [candidate("twenty"), candidate("reason"), candidate("note")]
                          + [candidate("note")] * 7, "pick": "twenty"})
    env = FakeEnvironment("twenty", "writing", {}, budget=1)
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="b", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(client, generator="b"), trace)
    assert result.status == "budget-lost" and result.placements[0].word == "reason"
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["selection_reason"] == "pick_filtered"
    assert turn["requested_pick"] == "twenty"
    assert len(model.requests) == 1


def test_empty_batches_keep_regenerating_until_a_candidate_survives(tmp_path):
    model = RecordedModel(*[{"candidates": [candidate("twenty")]}] * 3, "not json",
                          {"candidates": [candidate("note", "twenty", "writing")]})
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.8, ("note", "writing"): 0.7})
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="a", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(client, generator="a"), trace)
    assert result.status == "won" and result.placements_used == 1
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["selected"] == "note" and turn["regenerated"] is True
    assert [a["batch"] for a in turn["attempts"]] == [0, 1, 2, 3, 4]
    assert turn["llm"]["cost_usd"] == pytest.approx(0.0001)
    assert len(model.requests) == 5


def test_each_retry_names_every_candidate_filtered_earlier_in_the_turn(tmp_path):
    # Seen in the Pilot: (a) alternated between two Refused words because each retry named only the last one.
    model = RecordedModel({"candidates": [candidate("twenty")]}, "not json",
                          {"candidates": [candidate("writing")]},
                          {"candidates": [candidate("note", "twenty", "writing")]})
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.8, ("note", "writing"): 0.7})
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="a", game=Game("practice")) as trace:
        play_game(env, Game("practice"), Agent(client, generator="a"), trace)
    feedback = [r["messages"][-1]["content"] for r in model.requests[1:]]
    assert all("dont_repeat" in f for f in feedback)
    assert "twenty" in feedback[1] and "unusable" in feedback[1]
    rejected = json.loads(feedback[2][feedback[2].index("["):])
    assert rejected == [{"word": "twenty", "filter_reason": "on_board"},
                        {"word": "writing", "filter_reason": "on_board"}]


def test_max_batches_with_no_survivor_leave_an_incident_without_spending_a_placement(tmp_path):
    assert MAX_BATCHES == 10
    model = RecordedModel(*[{"candidates": [candidate("twenty")]}] * MAX_BATCHES)
    env = FakeEnvironment("twenty", "writing", {})
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="a", game=Game("practice")) as trace:
        with pytest.raises(CandidateExhausted, match="10 allowed batches"):
            play_game(env, Game("practice"), Agent(client, generator="a"), trace)
    events = read_trace(path)
    assert [e["event"] for e in events] == ["game_start", "turn", "incident"]
    assert events[1]["selected"] is None and events[1]["llm"]["cost_usd"] == pytest.approx(0.0002)
    assert events[-1]["placements_used"] == 0
    assert len(model.requests) == MAX_BATCHES


def test_startup_failure_records_an_incident_and_preserves_the_error(tmp_path):
    failure = RuntimeError("Game server unavailable")

    class UnavailableEnvironment:
        def start(self, game):
            raise failure

        def place(self, word):
            pytest.fail("A failed startup must not place a word")

    model = RecordedModel()
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="a", game=Game("practice")) as trace:
        with pytest.raises(RuntimeError) as error:
            play_game(UnavailableEnvironment(), Game("practice"), Agent(client, generator="a"), trace)

    assert error.value is failure
    assert model.requests == []
    events = read_trace(path)
    assert [event["event"] for event in events] == ["incident"]
    assert events[0]["error"] == "Game server unavailable"
    assert events[0]["error_type"] == "RuntimeError"
    assert events[0]["placements_used"] is None


@pytest.mark.parametrize("bad_output", [
    "not JSON", [], {"candidates": []},
    {"candidates": [candidate("note"), candidate("write")]},
    {"candidates": [{"word": 123, "intended_links": []}]},
    {"candidates": [{"word": "note", "intended_links": "twenty"}]},
])
def test_malformed_output_uses_the_one_regeneration_and_keeps_its_usage(tmp_path, bad_output):
    model = RecordedModel(bad_output, {"candidates": [candidate("note")]})
    env = FakeEnvironment("twenty", "writing", {}, budget=1)
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="a", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(client, generator="a"), trace)
    assert result.placements_used == 1 and result.placements[0].word == "note"
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["llm"]["cost_usd"] == 0.00004
    assert turn["attempts"][0]["error"]
    assert turn["attempts"][1]["error"] is None


def test_paid_api_failure_is_retained_in_the_turn_and_not_regenerated(tmp_path):
    body = {"id": "gen-broken", "model": "anthropic/claude-haiku-5.5", "choices": [],
            "usage": {"prompt_tokens": 91, "completion_tokens": 4, "cost": 0.00003}}
    path = tmp_path / "trace.jsonl"
    with OpenRouterClient(api_key="test", transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json=body))) as client:
        with TraceWriter(path, player="a", game=Game("practice")) as trace:
            with pytest.raises(OpenRouterError):
                play_game(FakeEnvironment("sun", "tea", {}), Game("practice"), Agent(client, generator="a"), trace)
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["llm"]["cost_usd"] == 0.00003
    assert turn["llm"]["calls"][0]["request_id"] == "gen-broken"
    assert turn["regenerated"] is False


def test_unplaced_candidates_are_traced_but_do_not_enter_the_next_turn_prompt(tmp_path):
    words = ["note", "reason", "pencil", "letter", "story", "number", "poem", "essay", "paper", "author"]
    model = RecordedModel(
        {"candidates": [candidate(w) for w in words], "pick": "note"},
        {"candidates": [candidate(w) for w in ["write"] * 10], "pick": "write"},
    )
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.6,
                          ("write", "writing"): 0.7, ("write", "note"): 0.5})
    path = tmp_path / "trace.jsonl"
    with model.client() as client, TraceWriter(path, player="b", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(client, generator="b"), trace)
    assert result.status == "won"
    state = json.loads(model.requests[1]["messages"][1]["content"].splitlines()[0])
    assert state["dont_repeat"] == ["twenty", "writing", "note"]
    assert "reason" not in model.requests[1]["messages"][1]["content"]
    first_turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert [c["word"] for c in first_turn["candidates"]] == words


def test_incomplete_output_is_regenerated_and_keeps_both_calls_in_the_trace(tmp_path):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={
            "id": f"gen-{len(requests)}", "model": "anthropic/claude-haiku-5.5",
            "choices": [{"finish_reason": "length" if len(requests) == 1 else "stop",
                         "message": {"content": '{"candidates":[{"word":"note","intended_links":[]}]}'}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.00002},
        })

    path = tmp_path / "trace.jsonl"
    with OpenRouterClient(api_key="test", transport=httpx.MockTransport(handle)) as client:
        with TraceWriter(path, player="a", game=Game("practice")) as trace:
            result = play_game(FakeEnvironment("sun", "tea", {}, budget=1), Game("practice"),
                               Agent(client, generator="a"), trace)
    assert result.placements[0].word == "note"
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["llm"]["cost_usd"] == 0.00004 and turn["regenerated"] is True
    assert turn["attempts"][0]["error"] == "Incomplete output: length"


def test_unknown_billing_on_a_lost_response_marks_the_turn_incomplete(tmp_path):
    def handle(request):
        raise httpx.ReadTimeout("lost response", request=request)

    path = tmp_path / "trace.jsonl"
    with OpenRouterClient(api_key="test", transport=httpx.MockTransport(handle)) as client:
        with TraceWriter(path, player="a", game=Game("practice")) as trace:
            with pytest.raises(OpenRouterError):
                play_game(FakeEnvironment("sun", "tea", {}), Game("practice"), Agent(client, generator="a"), trace)
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["llm"]["usage_complete"] is False
    assert turn["selected"] is None and turn["regenerated"] is False
