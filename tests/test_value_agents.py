"""Generators (c) and (J) through the Environment, OpenRouter, Jev and Trace seams."""

import hashlib
import json
import time

import httpx
import pytest

from linxicon_agent.agent.loop import Agent, play_game
from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.jev.calibration import CalibrationMap
from linxicon_agent.jev.client import JevClient, JevError
from linxicon_agent.trace.trace import TraceWriter, read_trace
from tests.test_agent import RecordedModel, candidate

WORDS = ["note", "score", "essay", "letter", "digit", "pen", "dozen", "story", "number", "script"]


class RecordedJev:
    """Answers like OpenRouter's Decisions API: raw p per (Board word, Candidate), default 0.1."""

    def __init__(self, p: dict[tuple[str, str], float]) -> None:
        self.p = p
        self.requests = []

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        state = body["state"]
        answers = {qid: {"type": "noul", "noul": self.p.get((state["board_word"], state["candidates"][int(qid[1:])]), 0.1)}
                   for qid in body["questions"]}
        return httpx.Response(200, json={
            "id": f"gen-dec-{len(self.requests)}", "model": "typesafe/jev-1.14-20261014",
            "answers": answers, "usage": {"input_tokens": 2000, "output_tokens": 20, "cost": 0.0001},
        })

    def client(self):
        return JevClient(api_key="test-key", transport=httpx.MockTransport(self))


@pytest.fixture
def calibration(tmp_path):
    """Raw 0 → 0, 0.5 → 0.2, 1 → 1, linear between."""
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps({"model": "typesafe/jev-1.14-20261014", "x": [0.0, 0.5, 1.0], "y": [0.0, 0.2, 1.0]}))
    return CalibrationMap.load(path)


def test_generator_j_places_the_highest_value_candidate_and_traces_its_scores(tmp_path, calibration):
    model = RecordedModel({"candidates": [candidate(w, "twenty") for w in WORDS]})
    jev = RecordedJev({("twenty", "note"): 0.95, ("twenty", "score"): 0.9, ("writing", "score"): 0.75})
    env = FakeEnvironment("twenty", "writing", {("score", "twenty"): 0.5, ("score", "writing"): 0.6})
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, jev.client() as client, \
            TraceWriter(path, player="J", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(llm, generator="J", jev=client, calibration=calibration), trace)

    assert result.status == "won"
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["selected"] == "score"
    assert turn["regenerated"] is False
    by_word = {c["word"]: c for c in turn["candidates"]}
    score = by_word["score"]
    assert score["p_raw"] == {"twenty": 0.9, "writing": 0.75}
    assert score["p"] == pytest.approx({"twenty": 0.84, "writing": 0.6})
    assert (score["P_S"], score["P_T"], score["m_S"], score["m_T"]) == pytest.approx((0.84, 0.6, 0.84, 0.6))
    assert score["V"] == pytest.approx(1.008)  # 0.84·0.6 + 0.5·(0.84·0.6 + 0.6·0.84)
    assert by_word["note"]["V"] == pytest.approx(0.0736)  # p 0.92 and 0.04
    assert turn["jev"]["cost_usd"] == pytest.approx(0.0002)
    assert turn["jev"]["input_tokens"] == 4000
    assert turn["jev"]["calibration_sha256"] == hashlib.sha256((tmp_path / "calibration.json").read_bytes()).hexdigest()

    assert sorted(r["state"]["board_word"] for r in jev.requests) == ["twenty", "writing"]
    request = jev.requests[0]
    assert request["model"] == "typesafe/jev-1.14-20261014"
    assert request["state"]["candidates"] == WORDS
    assert set(request["questions"]) == {f"c{i}" for i in range(10)}
    assert request["questions"]["c1"]["type"] == "noul"
    assert "`candidates[1]`" in request["questions"]["c1"]["instructions"]
    assert "temperature" not in request


MORE_WORDS = ["tally", "count", "prose", "verse", "ink", "quill", "pair", "tale", "sum", "text"]


def test_generator_j_below_tau_regenerates_once_then_places_the_best_of_both_batches(tmp_path, calibration):
    model = RecordedModel({"candidates": [candidate(w) for w in WORDS]},
                          {"candidates": [candidate(w) for w in MORE_WORDS]})
    jev = RecordedJev({("twenty", "note"): 0.95})  # every other p is raw 0.1 → 0.04
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.6}, budget=1)
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, jev.client() as client, \
            TraceWriter(path, player="J", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(llm, generator="J", jev=client, calibration=calibration), trace)

    assert result.status == "budget-lost"
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["regenerated"] is True
    assert turn["selected"] == "note"
    assert turn["selection_reason"] == "best_of_both"
    assert [c["batch"] for c in turn["candidates"]] == [0] * 10 + [1] * 10
    assert max(c["V"] for c in turn["candidates"] if c["batch"] == 1) == pytest.approx(0.0032)
    feedback = model.requests[1]["messages"][-1]["content"]
    assert "different" in feedback
    assert {"word": "note", "V": pytest.approx(0.0736)} in [
        {"word": c["word"], "V": c.get("V")} for c in json.loads(feedback[feedback.index("["):])]
    assert len(jev.requests) == 4
    assert turn["jev"]["cost_usd"] == pytest.approx(0.0004)


def test_generator_c_places_the_highest_value_from_its_own_probabilities_without_jev(tmp_path):
    def rated(word, p_start, p_target):
        return {**candidate(word, "twenty"), "p_start": p_start, "p_target": p_target}

    model = RecordedModel({"candidates": [rated("note", 0.9, 0.1), rated("score", 0.8, 0.7)]
                           + [rated(w, 0.2, 0.2) for w in WORDS[2:]]})
    env = FakeEnvironment("twenty", "writing", {("score", "twenty"): 0.5, ("score", "writing"): 0.6})
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, TraceWriter(path, player="c", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(llm, generator="c"), trace)

    assert result.status == "won"
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["selected"] == "score"
    assert turn["selection_reason"] == "best_value"
    score = next(c for c in turn["candidates"] if c["word"] == "score")
    assert (score["P_S"], score["P_T"], score["m_S"], score["m_T"]) == pytest.approx((0.8, 0.7, 0.8, 0.7))
    assert score["V"] == pytest.approx(1.12)  # 0.56 + 0.5·(0.56 + 0.56)
    assert "jev" not in turn
    item = model.requests[0]["response_format"]["json_schema"]["schema"]["properties"]["candidates"]["items"]
    assert {"p_start", "p_target"} <= set(item["required"])


def test_generator_j_asks_jev_only_about_new_pairs_on_the_sides_not_floating_words(tmp_path, calibration):
    second = [w for w in WORDS if w != "pen"] + ["quill"]
    model = RecordedModel({"candidates": [candidate(w) for w in WORDS]},
                          {"candidates": [candidate(w) for w in second]})
    jev = RecordedJev({("twenty", "pen"): 0.95, ("writing", "pen"): 0.9,
                       ("twenty", "quill"): 0.99, ("writing", "quill"): 0.99})
    env = FakeEnvironment("twenty", "writing", {("quill", "twenty"): 0.5, ("quill", "writing"): 0.6})
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, jev.client() as client, \
            TraceWriter(path, player="J", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(llm, generator="J", jev=client, calibration=calibration), trace)

    assert result.status == "won"
    assert [p.word for p in result.placements] == ["pen", "quill"]  # pen stays on the Board, floating
    assert sorted((r["state"]["board_word"], tuple(r["state"]["candidates"])) for r in jev.requests[2:]) == [
        ("twenty", ("quill",)), ("writing", ("quill",))]
    turns = [e for e in read_trace(path) if e["event"] == "turn"]
    assert turns[1]["candidates"][0]["p_raw"] == {"twenty": 0.1, "writing": 0.1}  # note, from the cache


def test_jev_failure_stops_the_turn_with_an_incident_and_no_placement(tmp_path, calibration):
    model = RecordedModel({"candidates": [candidate(w) for w in WORDS]})
    jev = RecordedJev({})

    def failing(request):
        if json.loads(request.content)["state"]["board_word"] == "writing":
            return httpx.Response(502, json={"error": {"message": "upstream"}})
        return jev(request)

    env = FakeEnvironment("twenty", "writing", {})
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, \
            JevClient(api_key="test-key", transport=httpx.MockTransport(failing)) as client, \
            TraceWriter(path, player="J", game=Game("practice")) as trace, pytest.raises(JevError):
        play_game(env, Game("practice"), Agent(llm, generator="J", jev=client, calibration=calibration), trace)

    events = read_trace(path)
    assert [e["event"] for e in events] == ["game_start", "turn", "incident"]
    turn = events[1]
    assert turn["selected"] is None
    assert "Jev request failed" in turn["error"]
    assert turn["jev"]["usage_complete"] is False
    assert turn["jev"]["cost_usd"] == pytest.approx(0.0001)  # the call that answered
    assert turn["llm"]["cost_usd"] == pytest.approx(0.00002)


def test_generator_j_places_the_first_batch_best_when_the_regeneration_is_unusable(tmp_path, calibration):
    model = RecordedModel({"candidates": [candidate(w) for w in WORDS]}, "not json")
    jev = RecordedJev({("twenty", "note"): 0.95})
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.6}, budget=1)
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, jev.client() as client, \
            TraceWriter(path, player="J", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(llm, generator="J", jev=client, calibration=calibration), trace)

    assert [p.word for p in result.placements] == ["note"]
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["regenerated"] is True
    assert turn["selection_reason"] == "best_of_both"
    assert turn["attempts"][1]["error"]


def test_generator_j_regenerates_past_empty_batches_and_still_gets_one_below_tau_retry(tmp_path, calibration):
    # Batches with no survivor don't use up the below-τ regeneration.
    model = RecordedModel(*[{"candidates": [candidate("twenty")] * 10}] * 2,
                          {"candidates": [candidate(w) for w in WORDS]},
                          {"candidates": [candidate(w) for w in MORE_WORDS]})
    jev = RecordedJev({("twenty", "note"): 0.95})
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.6}, budget=1)
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, jev.client() as client, \
            TraceWriter(path, player="J", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(llm, generator="J", jev=client, calibration=calibration), trace)

    assert [p.word for p in result.placements] == ["note"]
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["selection_reason"] == "best_of_both"
    assert [a["batch"] for a in turn["attempts"]] == [0, 1, 2, 3]
    assert len(model.requests) == 4 and len(jev.requests) == 4


def test_generator_j_traces_the_turn_s_jev_wait_not_the_sum_of_its_parallel_calls(tmp_path, calibration):
    model = RecordedModel({"candidates": [candidate(w) for w in WORDS]})
    jev = RecordedJev({("twenty", "score"): 0.9, ("writing", "score"): 0.9})

    def slow(request):
        time.sleep(0.2)
        return jev(request)

    env = FakeEnvironment("twenty", "writing", {("score", "twenty"): 0.5, ("score", "writing"): 0.6})
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, JevClient(api_key="test-key", transport=httpx.MockTransport(slow)) as client, \
            TraceWriter(path, player="J", game=Game("practice")) as trace:
        play_game(env, Game("practice"), Agent(llm, generator="J", jev=client, calibration=calibration), trace)

    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert len(turn["jev"]["calls"]) == 2
    assert 200 <= turn["jev"]["latency_ms"] < 350  # the two requests overlap; their sum is ≥ 400
