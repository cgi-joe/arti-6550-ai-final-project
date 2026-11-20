"""The generic-verb Nudge through the Environment, OpenRouter, Jev and Trace seams."""

import hashlib
import json

import pytest

from linxicon_agent.agent.loop import Agent, play_game
from linxicon_agent.agent.prompts import NUDGES
from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.trace.trace import TraceWriter, read_trace
from tests.test_agent import RecordedModel, candidate
from tests.test_value_agents import RecordedJev, calibration  # calibration is a pytest fixture

# sun/tea: fog, mist, yak and elk form no Link, ant Links sun, dog bridges ant and tea.
# Turns 3 and 5 are stuck: each switches the Anchor Pair after 2 Placements without a new Link.
WORDS = ["fog", "mist", "yak", "elk", "ant", "dog"]
STUCK = [False, False, True, False, True, False]
SCORES = {("fog", "sun"): 0.39, ("mist", "tea"): 0.38, ("ant", "sun"): 0.8, ("dog", "ant"): 0.9, ("dog", "tea"): 0.9}


def output(generator, word):
    """One batch whose only surviving Candidate is `word` (the others are duplicates)."""
    if generator == "a":
        return {"candidates": [candidate(word)]}
    if generator == "c":
        return {"candidates": [{**candidate(word), "p_start": 0.9, "p_target": 0.9}] * 10}
    return {"candidates": [candidate(word)] * 10, **({"pick": word} if generator == "b" else {})}


def play(tmp_path, generator, calibration, outputs=None, **settings):
    """Play WORDS in order; the model's requests and the Trace's turns."""
    model, jev = RecordedModel(*(outputs or [output(generator, w) for w in WORDS])), RecordedJev({})
    path = tmp_path / f"{generator}-{settings.get('nudge')}.jsonl"
    with model.client() as llm, jev.client() as client, \
            TraceWriter(path, player=generator, game=Game("practice")) as trace:
        # (J) with τ = 0 places its one survivor without the below-τ regeneration; τ never enters a prompt.
        extra = {"jev": client, "calibration": calibration, "tau": 0.0} if generator == "J" else {}
        result = play_game(FakeEnvironment("sun", "tea", SCORES), Game("practice"),
                           Agent(llm, generator=generator, **extra, **settings), trace)
    assert result.status == "won" and [p.word for p in result.placements] == WORDS
    return model.requests, [e for e in read_trace(path) if e["event"] == "turn"]


def state(request):
    return json.loads(request["messages"][1]["content"].splitlines()[0])


def untipped(request):
    """The request's messages with the tip taken out of the Board state."""
    system, user = request["messages"]
    head, rest = user["content"].split("\n", 1)
    board = json.loads(head)
    board.pop("tip", None)
    return [system, {**user, "content": json.dumps(board) + "\n" + rest}]


# SHA-256 of every request's messages in `play`, as main sent them before the Nudge existed (bf9511a).
# The Roster is frozen (spec §8): a Player without a Nudge must keep these byte for byte.
ROSTER_PROMPTS = {
    "a": "b0b1d45045d31bb02e378929045e6b4d52a404286c0db9901662905d377af99a",
    "b": "082b798b63b69b3e310c7797bf2de51f1c7d8916c8c0ba6113b37beb7a58b948",
    "c": "daa3fe800b070e352300a7b40918942148e63cca24ab42b899f892e51a12a02a",
    "J": "cd592d99a73c4a1d140f9ab031dd7cc6fdfc35f1b32e3880db71baeffdbbb7a7",
}


@pytest.mark.parametrize("generator", ["a", "b", "c", "J"])
def test_without_a_nudge_the_roster_s_prompts_and_turns_are_unchanged(tmp_path, calibration, generator):
    requests, turns = play(tmp_path, generator, calibration)
    sent = json.dumps([r["messages"] for r in requests]).encode()
    assert hashlib.sha256(sent).hexdigest() == ROSTER_PROMPTS[generator]
    assert not any("tip" in state(r) for r in requests)
    assert not any("nudge" in t for t in turns)


@pytest.mark.parametrize("generator", ["a", "b", "c", "J"])
def test_the_nudge_adds_its_tip_on_stuck_turns_only_and_the_trace_flags_every_turn(tmp_path, calibration, generator):
    plain, _ = play(tmp_path, generator, calibration)
    requests, turns = play(tmp_path, generator, calibration, nudge="generic-verbs")
    assert [state(r).get("tip") for r in requests] == [NUDGES["generic-verbs"] if s else None for s in STUCK]
    assert [untipped(r) for r in requests] == [r["messages"] for r in plain]  # nothing else changes
    assert [t["nudge"] for t in turns] == STUCK


def test_an_unknown_nudge_is_refused():
    with pytest.raises(ValueError, match="Unknown nudge 'generic-verb'"):
        Agent(object(), generator="c", nudge="generic-verb")


def test_a_regeneration_on_a_stuck_turn_keeps_the_tip(tmp_path, calibration):
    weak = {"candidates": [{**candidate("yak"), "p_start": 0.1, "p_target": 0.1}] * 10}  # V 0.02 < τ
    outputs = [output("c", w) for w in WORDS]
    outputs[2:2] = [weak]
    requests, turns = play(tmp_path, "c", calibration, outputs, nudge="generic-verbs")
    assert turns[2]["regenerated"] is True
    assert ["tip" in state(r) for r in requests] == [False, False, True, True, False, True, False]
