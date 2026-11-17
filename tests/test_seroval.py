import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from linxicon_agent.adapter.seroval import (
    JSError,
    SerovalError,
    decode_response,
    encode_args,
    extract_page_state,
    parse_literal,
)

FIXTURES = Path(__file__).parent / "fixtures"
LINX = FIXTURES / "linxicon"


def fixture(name: str) -> str:
    return (LINX / name).read_text()


# --- encoding -------------------------------------------------------------

def test_encodes_practice_submit_like_the_browser():
    # Shape recorded from the site's own client (seroval toJSONAsync).
    body = encode_args({"playId": "p", "word": "church", "baseRevision": 0,
                        "idempotencyKey": "k", "roundId": "r"})
    assert json.loads(body) == {
        "t": {"t": 9, "i": 0, "a": [{"t": 10, "i": 1, "p": {
            "k": ["playId", "word", "baseRevision", "idempotencyKey", "roundId"],
            "v": [{"t": 1, "s": "p"}, {"t": 1, "s": "church"}, {"t": 0, "s": 0},
                  {"t": 1, "s": "k"}, {"t": 1, "s": "r"}]}, "o": 0}], "o": 0},
        "f": 127, "m": [],
    }


def test_encodes_bools_and_positional_lists():
    body = json.loads(encode_args(["ocean", "fire"], "water", True, False))
    assert body["t"]["a"] == [
        {"t": 9, "i": 1, "a": [{"t": 1, "s": "ocean"}, {"t": 1, "s": "fire"}], "o": 0},
        {"t": 1, "s": "water"},
        {"t": 2, "s": 2},
        {"t": 2, "s": 3},
    ]


@pytest.mark.parametrize("bad", ['say "hi"', "a<b", 1.5, None])
def test_refuses_to_encode_what_it_cannot_escape(bad):
    with pytest.raises(SerovalError):
        encode_args(bad)


# --- literal parsing ------------------------------------------------------

def test_parses_literal_subset():
    src = ('$R[0]={a:!0,b:!1,c:null,d:void 0,e:-1,f:0.0649,g:1e-7,"h-i":"x\\"y\\n\\u00e9",'
           'j:$R[1]=[$R[2]={k:1}],l:new Date("2026-11-17T14:57:35.051Z"),m:1/0}')
    assert parse_literal(src) == {
        "a": True, "b": False, "c": None, "d": None, "e": -1, "f": 0.0649, "g": 1e-7,
        "h-i": 'x"y\né', "j": [{"k": 1}],
        "l": datetime(2026, 11, 17, 14, 57, 35, 51000, tzinfo=UTC), "m": float("inf"),
    }


def test_resolves_back_references():
    v = parse_literal("$R[0]=[$R[1]={a:1},$R[1]]")
    assert v[0] is v[1]


@pytest.mark.parametrize("src", ["$R[3]", "new Map([])", "{a:1", "{a:1}x", '"\\q"'])
def test_rejects_anything_outside_the_subset(src):
    with pytest.raises(SerovalError):
        parse_literal(src)


# --- recorded responses ---------------------------------------------------

def test_decodes_updated_placement():
    v = decode_response(fixture("submit_updated.txt"))
    assert v["kind"] == "updated"
    assert v["status"] == "in_progress"
    assert [c["word"] for c in v["acceptedWord"]["connections"]] == ["lost", "limit"]
    assert isinstance(v["acceptedWord"]["acceptedAt"], datetime)


@pytest.mark.parametrize("name, expected", [
    ("submit_replayed.txt", {"kind": "replayed"}),
    ("submit_rejected_duplicate.txt", {"kind": "rejected", "reason": "duplicate_word"}),
    ("submit_rejected_invalid.txt", {"kind": "rejected", "reason": "invalid_word"}),
    ("submit_stale.txt", {"kind": "stale", "currentRevision": 1}),
])
def test_decodes_other_placement_outcomes(name, expected):
    v = decode_response(fixture(name))
    assert expected.items() <= v.items()


def test_decodes_update_semantics_scores():
    v = decode_response(fixture("semantics_ok.txt"))
    assert [(e["from"], e["to"], e["score"]) for e in v] == [
        ("node-ocean", "node-water", 0.6),
        ("node-river", "node-water", 0.4818456686209671),
        ("node-fire", "node-water", 0.4),
    ]


def test_decodes_thrown_error():
    v = decode_response(fixture("semantics_error.txt"))
    assert isinstance(v, JSError)
    assert v.message == '"qzxqzv" not found in dictionary.'


def test_decodes_void_response():
    assert decode_response('((self.$R=self.$R||{})["server-fn:0"]=[],void 0)') is None


def test_rejects_unrecognised_response():
    with pytest.raises(SerovalError):
        decode_response("<html>Bad gateway</html>")


# --- page state -----------------------------------------------------------

def test_extracts_daily_page_state():
    state = extract_page_state((FIXTURES / "daily_page_1008.html").read_text())
    assert state["gameId"] == 1008
    assert state["starters"] == {"tl": "permanent", "br": "suggest", "similarity": 0.0289}
    assert state["dailySession"]["status"] == "in_progress"


def test_extracts_practice_page_state():
    state = extract_page_state(fixture("practice_page_fresh.html"))
    assert state["gameType"] == "practice"
    assert state["practiceSession"]["revision"] == 0
    assert [w["label"] for w in state["words"]] == [state["starters"]["tl"], state["starters"]["br"]]


def test_page_without_state_fails_loudly():
    with pytest.raises(SerovalError, match="found 0"):
        extract_page_state("<html></html>")
