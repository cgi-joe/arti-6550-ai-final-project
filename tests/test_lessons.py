"""Lessons: the edit rules, the store, the game summary and the writer call."""

import json

import httpx
import pytest

from linxicon_agent.agent.openrouter import OpenRouterClient, OpenRouterError
from linxicon_agent.kb.lessons import (CAP, Lesson, LessonBook, game_summary, game_words, render, write_lessons)
from tests.test_value_agents import calibration  # noqa: F401  (a pytest fixture)


def op(kind, id="", rule="", examples=(), replaces=""):
    return {"op": kind, "id": id, "rule": rule, "examples": list(examples), "replaces": replaces}


def book(*rules):
    """A LessonBook holding `rules` at count 2, ids L1, L2, ..."""
    b = LessonBook()
    b.apply([op("ADD", rule=r) for r in rules], game_words=set())
    return b


# The edit rules (ExpeL/ACE): code applies the writer's operations; the writer never rewrites the list.

def test_add_starts_a_lesson_at_count_2_with_the_next_id():
    b = LessonBook()
    applied, refused = b.apply([op("ADD", rule="Synonyms link reliably", examples=["big", "large"])],
                               game_words=set())
    assert b.lessons == (Lesson("L1", "Synonyms link reliably", ("big", "large"), 2),)
    assert applied == [op("ADD", rule="Synonyms link reliably", examples=["big", "large"]) | {"id": "L1"}]
    assert refused == []


def test_ids_are_never_reused_after_a_lesson_is_removed():
    b = book("One rule here")
    b.apply([op("DOWNVOTE", "L1"), op("DOWNVOTE", "L1"), op("ADD", rule="Another rule here")], game_words=set())
    assert [x.id for x in b.lessons] == ["L2"]


def test_upvote_and_edit_add_one_and_downvote_removes_at_zero():
    b = book("First rule here", "Second rule here")
    b.apply([op("UPVOTE", "L1"), op("EDIT", "L2", rule="Second rule, sharper", examples=["set"]),
             op("DOWNVOTE", "L1")], game_words=set())
    assert b.lessons == (Lesson("L1", "First rule here", (), 2), Lesson("L2", "Second rule, sharper", ("set",), 3))
    b.apply([op("DOWNVOTE", "L1"), op("DOWNVOTE", "L1")], game_words=set())
    assert [x.id for x in b.lessons] == ["L2"]


def test_a_full_book_refuses_an_add_unless_it_replaces_a_lowest_counted_lesson():
    b = book(*[f"Rule number {i}" for i in range(CAP)])
    b.apply([op("UPVOTE", "L1")], game_words=set())
    _, refused = b.apply([op("ADD", rule="A ninth rule"), op("ADD", rule="A ninth rule", replaces="L1")],
                         game_words=set())
    assert [r["reason"] for r in refused] == ["full: replaces must name a lowest-counted lesson"] * 2
    applied, refused = b.apply([op("ADD", rule="A ninth rule", replaces="L2")], game_words=set())
    assert refused == [] and len(b.lessons) == CAP
    assert "L2" not in [x.id for x in b.lessons] and b.lessons[-1].id == f"L{CAP + 1}"


@pytest.mark.parametrize("bad, reason", [
    (op("ADD", rule="Try the word funeral near label"), "rule names this game's words: funeral, label"),
    (op("ADD", rule="LABEL-like words link"), "rule names this game's words: label"),
    (op("ADD", rule=""), "rule must be 1-200 characters"),
    (op("ADD", rule="x" * 201), "rule must be 1-200 characters"),
    (op("ADD", rule="Fine rule", examples=["a", "b", "c", "d"]), "at most 3 examples"),
    (op("ADD", rule="Fine rule", examples=["Big"]), "examples must be words of 3-15 lowercase letters"),
    (op("EDIT", "L9", rule="Fine rule"), "no lesson L9"),
    (op("UPVOTE", "L9"), "no lesson L9"),
    (op("EDIT", "L1", rule="Mentions funeral"), "rule names this game's words: funeral"),
    (op("PIN", "L1"), "unknown op PIN"),
])
def test_a_bad_operation_is_refused_and_leaves_the_book_unchanged(bad, reason):
    b = book("Existing rule")
    before = b.lessons
    applied, refused = b.apply([bad], game_words={"label", "funeral", "tower"})
    assert applied == [] and refused == [bad | {"reason": reason}] and b.lessons == before


def test_examples_may_be_this_games_words():
    b = LessonBook()
    _, refused = b.apply([op("ADD", rule="Funeral rites link to ceremony words", examples=["label"])],
                         game_words={"label"})
    assert refused == [] and b.lessons[0].examples == ("label",)


def test_render_lists_rules_with_examples_and_is_empty_for_no_lessons():
    assert render(()) == ""
    text = render(book("Synonyms link reliably", "Verbs with many senses link widely").lessons)
    assert text.startswith("Lessons from your past games")
    assert "- Synonyms link reliably" in text and "- Verbs with many senses link widely" in text
    b = LessonBook()
    b.apply([op("ADD", rule="Verbs with many senses link widely", examples=["set", "draw"])], game_words=set())
    assert "- Verbs with many senses link widely (e.g. set, draw)" in render(b.lessons)
    assert "L1" not in render(b.lessons)  # ids and counts are the writer's bookkeeping, not the Player's


# The store: one line per completed Game, each with the whole book after it.

def test_the_store_appends_one_line_per_game_and_loads_the_book_after_any_game(tmp_path):
    path = tmp_path / "lessons.jsonl"
    b = LessonBook()
    for n, rule in enumerate(["First rule here", "Second rule here"], 1):
        applied, refused = b.apply([op("ADD", rule=rule)], game_words=set())
        write_lessons(path, b, game=f"run/{n:02d}", n=n, applied=applied, refused=refused, error=None,
                      request_id=f"gen-{n}")
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert [x["n"] for x in lines] == [1, 2] and lines[1]["request_id"] == "gen-2"
    assert LessonBook.load(path).lessons == b.lessons
    assert [x.rule for x in LessonBook.load(path, after=1).lessons] == ["First rule here"]
    with pytest.raises(ValueError, match="no line after Game 3"):
        LessonBook.load(path, after=3)
    # Ids carry on after a load: L1 and L2 are taken.
    later = LessonBook.load(path)
    later.apply([op("ADD", rule="Third rule here")], game_words=set())
    assert later.lessons[-1].id == "L3"


def test_a_book_has_a_stable_sha256_of_its_lessons():
    assert book("Same rule").sha256 == book("Same rule").sha256 != book("Other rule").sha256


# The game summary the writer reads.

EVENTS = [
    {"event": "game_start", "tl": "label", "br": "funeral"},
    {"event": "turn"},
    {"event": "placement", "n": 1, "word": "xqzt", "outcome": "refused", "reason": "invalid", "scores": []},
    {"event": "placement", "n": 2, "word": "tag", "outcome": "linked", "reason": None,
     "scores": [["label", 0.6], ["funeral", 0.1]]},
    {"event": "placement", "n": 3, "word": "burial", "outcome": "unlinked", "reason": None,
     "scores": [["label", 0.05], ["funeral", 0.38], ["tag", 0.02]]},
    {"event": "game_end", "status": "budget-lost", "placements_used": 3},
]


def test_the_summary_lists_each_placement_with_its_best_pair_score():
    assert game_summary(EVENTS) == {
        "start": "label", "target": "funeral", "result": "budget-lost", "placements_used": 3,
        "placements": [
            {"n": 1, "word": "xqzt", "outcome": "refused (invalid)"},
            {"n": 2, "word": "tag", "outcome": "linked", "best": {"board_word": "label", "score": 0.6,
                                                                   "clears_threshold": True}},
            {"n": 3, "word": "burial", "outcome": "unlinked",
             "best": {"board_word": "funeral", "score": 0.38, "clears_threshold": False}},
        ]}
    assert game_words(EVENTS) == {"label", "funeral", "xqzt", "tag", "burial"}


def test_a_stopped_game_is_summarised_as_stopped():
    events = EVENTS[:-1] + [{"event": "incident", "error": "...", "error_type": "CandidateExhausted"}]
    assert game_summary(events)["result"] == "stopped" and game_summary(events)["placements_used"] == 3


# The writer call: one OpenRouter request; an unusable answer leaves the book unchanged.

class Writer:
    def __init__(self, *outputs):
        self.outputs, self.requests = list(outputs), []

    def __call__(self, request):
        self.requests.append(json.loads(request.content))
        out = self.outputs.pop(0)
        return httpx.Response(200, json={
            "id": f"gen-w{len(self.requests)}", "model": "anthropic/claude-haiku-5.5",
            "choices": [{"finish_reason": "stop", "message": {"content": out if isinstance(out, str)
                                                              else json.dumps(out)}}],
            "usage": {"prompt_tokens": 500, "completion_tokens": 80, "cost": 0.0001}})

    def client(self):
        return OpenRouterClient(api_key="k", transport=httpx.MockTransport(self))


def test_the_writer_sees_the_book_with_ids_and_counts_and_the_summary_and_its_ops_are_applied():
    b = book("Existing rule")
    writer = Writer({"ops": [op("UPVOTE", "L1"), op("ADD", rule="Funeral words help")]})
    with writer.client() as client:
        result = b.learn(client, EVENTS)
    [request] = writer.requests
    assert request["response_format"]["json_schema"]["name"] == "lesson_ops"
    sent = json.loads(request["messages"][1]["content"])
    assert sent["lessons"] == [{"id": "L1", "rule": "Existing rule", "examples": [], "count": 2}]
    assert sent["game"] == game_summary(EVENTS)
    assert "never rewrite" in request["messages"][0]["content"].lower()
    assert [x.count for x in b.lessons] == [3] and result.error is None
    assert [r["reason"] for r in result.refused] == ["rule names this game's words: funeral"]
    assert result.request_id == "gen-w1"


def test_the_writer_is_told_the_limits_the_code_enforces():
    # On Nov 20 a Sonnet writer's every ADD was refused: phrases as examples, a rule over 200 characters.
    writer = Writer({"ops": []})
    with writer.client() as client:
        book().learn(client, EVENTS)
    [request] = writer.requests
    prompt = request["messages"][0]["content"]
    assert "at most 200 characters" in prompt
    assert "single lowercase words of 3-15 letters" in prompt
    fields = request["response_format"]["json_schema"]["schema"]["properties"]["ops"]["items"]["properties"]
    assert "200 characters" in fields["rule"]["description"]
    assert "single lowercase word" in fields["examples"]["items"]["description"]


@pytest.mark.parametrize("output", ["not json", {"ops": "nope"}, {"other": []}])
def test_an_unusable_writer_answer_leaves_the_book_unchanged_and_is_recorded(output):
    b = book("Existing rule")
    with Writer(output).client() as client:
        result = b.learn(client, EVENTS)
    assert b.lessons == book("Existing rule").lessons
    assert result.error and result.applied == [] and result.refused == []


def test_a_failed_writer_request_raises():
    def fail(request):
        return httpx.Response(402, json={"error": "Payment Required"})
    with OpenRouterClient(api_key="k", transport=httpx.MockTransport(fail)) as client, \
            pytest.raises(OpenRouterError):
        book("Existing rule").learn(client, EVENTS)


# The Player: its prompt shows the book on every turn, next to the rules.

def test_a_players_system_prompt_carries_the_lessons_on_every_turn_and_its_turns_name_them(tmp_path):
    from linxicon_agent.agent.loop import Agent, play_game
    from linxicon_agent.agent.prompts import RULES
    from linxicon_agent.env.environment import FakeEnvironment, Game
    from linxicon_agent.trace.trace import TraceWriter, read_trace
    from tests.test_agent import RecordedModel, candidate

    lessons = book("Synonyms link reliably", "Verbs with many senses link widely").lessons
    # Turn 1's first batch is all Board words (regenerated); then note and write win.
    model = RecordedModel({"candidates": [candidate("twenty")] * 10, "pick": "twenty"},
                          {"candidates": [candidate("note")] * 10, "pick": "note"},
                          {"candidates": [candidate("write")] * 10, "pick": "write"})
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.6, ("write", "writing"): 0.8,
                                                ("write", "note"): 0.5})
    path = tmp_path / "t.jsonl"
    with model.client() as client, TraceWriter(path, player="b", game=Game("practice")) as trace:
        agent = Agent(client, generator="b", lessons=lessons)
        assert play_game(env, Game("practice"), agent, trace).status == "won"
    assert len(model.requests) == 3
    assert all(r["messages"][0]["content"] == RULES + "\n\n" + render(lessons) for r in model.requests)
    assert [t["lessons"] for t in read_trace(path) if t["event"] == "turn"] == [["L1", "L2"]] * 2


def test_an_empty_book_leaves_the_prompt_as_the_baselines():
    from linxicon_agent.agent.prompts import RULES, messages
    assert messages({}, "b", lessons=render(()))[0]["content"] == RULES == messages({}, "b")[0]["content"]


@pytest.mark.parametrize("generator, first", [
    ("b", "not json"),  # an unusable answer's retry
    ("J", None),        # (J)'s below-τ regeneration
])
def test_every_retry_prompt_keeps_the_lessons(tmp_path, calibration, generator, first):
    from linxicon_agent.agent.loop import Agent, play_game
    from linxicon_agent.agent.prompts import RULES
    from linxicon_agent.env.environment import FakeEnvironment, Game
    from linxicon_agent.trace.trace import TraceWriter
    from tests.test_agent import RecordedModel, candidate
    from tests.test_value_agents import RecordedJev

    lessons = book("Synonyms link reliably").lessons
    pick = {"pick": "note"} if generator == "b" else {}
    batch = {"candidates": [candidate("note")] * 10, **pick}
    model = RecordedModel(first if first else batch, batch)
    env = FakeEnvironment("twenty", "writing", {("note", "twenty"): 0.6, ("note", "writing"): 0.6})
    extra = {"jev": None, "calibration": calibration, "tau": 1.0} if generator == "J" else {}
    with model.client() as client, RecordedJev({}).client() as jev, \
            TraceWriter(tmp_path / "t.jsonl", player=generator, game=Game("practice")) as trace:
        if generator == "J":
            extra["jev"] = jev
        assert play_game(env, Game("practice"), Agent(client, generator=generator, lessons=lessons, **extra),
                         trace).status == "won"
    assert len(model.requests) == 2
    assert all(r["messages"][0]["content"] == RULES + "\n\n" + render(lessons) for r in model.requests)
