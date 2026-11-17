"""The Environment seam: start(game) -> Observation, place(word) -> PlacementResult."""

import json
from pathlib import Path

import httpx
import pytest

from linxicon_agent.adapter.client import LinxiconClient
from linxicon_agent.env.environment import (
    FakeEnvironment,
    Game,
    GameOver,
    LinxiconEnvironment,
    RulesMismatch,
)
from linxicon_agent.env.rules import Link

# Real Pair Scores from the twenty/writing Practice round of 2026-11-17.
SCORES = {("note", "twenty"): 0.6, ("note", "writing"): 0.3235520246102299,
          ("write", "writing"): 0.7657854989291563, ("note", "write"): 0.4400633080777432,
          ("reason", "writing"): 0.008594533088546541}


def fake(budget=48):
    return FakeEnvironment("twenty", "writing", SCORES, budget=budget)


def test_start_shows_only_the_two_pair_words():
    obs = fake().start(Game("practice"))
    assert (obs.tl, obs.br, obs.board, obs.links) == ("twenty", "writing", ("twenty", "writing"), ())
    assert (obs.placements_used, obs.placements_left, obs.status, obs.chain) == (0, 48, "in_progress", None)


def test_a_linked_placement_draws_its_link_and_an_unlinked_one_floats():
    env = fake()
    env.start(Game("practice"))
    r = env.place("note")
    assert r.placement.outcome == "linked"
    assert dict(r.placement.scores) == {"twenty": 0.6, "writing": 0.3235520246102299}
    assert r.added == (Link("note", "twenty", 0.6),)
    r = env.place("reason")
    assert r.placement.outcome == "unlinked" and r.added == ()
    assert r.observation.board == ("twenty", "writing", "note", "reason")
    assert r.observation.links == (Link("note", "twenty", 0.6),)
    assert r.observation.placements_used == 2 and r.observation.placements_left == 46


def test_refused_placements_cost_a_placement_and_leave_the_board_alone():
    env = FakeEnvironment("twenty", "writing", SCORES, dictionary={"note", "write"})
    env.start(Game("practice"))
    outcomes = [env.place(w).placement for w in ["Twenty ", "x1", "zzzq", "note", "note"]]
    assert [(p.word, p.outcome, p.reason) for p in outcomes] == [
        ("twenty", "refused", "duplicate"),  # trimmed and lowercased first, as the site does
        ("x1", "refused", "invalid"),
        ("zzzq", "refused", "invalid"),  # not in the game's dictionary
        ("note", "linked", None),
        ("note", "refused", "duplicate"),
    ]
    obs = env.place("write").observation
    assert obs.board == ("twenty", "writing", "note", "write")
    assert obs.placements_used == 6 and obs.placements_left == 42


def test_joining_the_two_sides_wins_and_reports_the_chain():
    env = fake()
    env.start(Game("practice"))
    env.place("note")
    obs = env.place("write").observation
    assert obs.status == "won"
    assert obs.chain == ("twenty", "note", "write", "writing")
    with pytest.raises(GameOver):
        env.place("pen")


def test_the_chain_is_the_strongest_of_the_shortest_paths():
    scores = {("ant", "sun"): 0.5, ("bee", "sun"): 0.9, ("dog", "tea"): 0.5, ("yak", "ant"): 0.5,
              ("yak", "bee"): 0.9, ("yak", "dog"): 0.5}
    env = FakeEnvironment("sun", "tea", scores)
    env.start(Game("practice"))
    for w in ["ant", "bee", "dog"]:
        env.place(w)
    # yak opens sun-ant-yak-dog-tea and sun-bee-yak-dog-tea; the second is stronger
    assert env.place("yak").observation.chain == ("sun", "bee", "yak", "dog", "tea")


def test_running_out_of_placements_is_budget_lost():
    env = fake(budget=3)
    env.start(Game("practice"))
    statuses = [env.place(w).observation.status for w in ["reason", "x", "reason"]]
    assert statuses == ["in_progress", "in_progress", "budget-lost"]


FILLER = [f"{a}{b}{c}" for a in "bcd" for b in "aeiou" for c in "fgklmnprst"][:48]


def test_filling_the_board_to_50_words_is_game_cap_lost_even_on_the_last_placement():
    env = fake(budget=48)
    env.start(Game("practice"))
    for w in FILLER[:47]:
        assert env.place(w).observation.status == "in_progress"
    obs = env.place(FILLER[47]).observation
    assert len(obs.board) == 50 and obs.placements_left == 0
    assert obs.status == "game-cap-lost"


def test_refusals_do_not_fill_the_board():
    env = fake(budget=60)
    env.start(Game("practice"))
    for w in FILLER[:47]:
        env.place(w)
    obs = env.place("note1").observation  # Refused: the Board still has room
    assert obs.status == "in_progress" and len(obs.board) == 49


# --- LinxiconEnvironment on recorded HTTP ------------------------------------

LINX = Path(__file__).parent / "fixtures" / "linxicon"


class RecordedSite:
    """Answers like linxicon.com from recorded responses: pages in order, submits by word."""

    def __init__(self, pages: list[str], submits: dict[str, str]) -> None:
        self.pages = [(LINX / p).read_text() for p in pages]
        self.submits = {w: (LINX / f).read_text() for w, f in submits.items()}
        self.requests: list[httpx.Request] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        if req.method == "GET":
            return httpx.Response(200, text=self.pages.pop(0))
        if req.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
            return httpx.Response(302, headers={"location": "/play/practice"})
        word = json.loads(req.content)["t"]["a"][0]["p"]["v"][1]["s"]
        return httpx.Response(200, text=self.submits[word])

    def client(self) -> LinxiconClient:
        return LinxiconClient(functions={n: n[0] * 64 for n in ["submit-linxicon-practice-word",
                                                                 "retry-linxicon-practice", "new-linxicon-practice"]},
                              transport=httpx.MockTransport(self), sleep=lambda s: None)


def test_linxicon_plays_a_recorded_won_round():
    site = RecordedSite(["twenty_writing/page_fresh.html"],
                        {"note": "twenty_writing/submit_note.txt", "write": "twenty_writing/submit_write.txt"})
    env = LinxiconEnvironment(site.client())
    assert env.start(Game("practice")).board == ("twenty", "writing")
    assert env.place("note").added == (Link("note", "twenty", 0.6),)
    obs = env.place("write").observation
    assert obs.status == "won" and obs.chain == ("twenty", "note", "write", "writing")


def test_linxicon_refusal_by_the_game_is_refused_invalid():
    site = RecordedSite(["twenty_writing/page_fresh.html"], {"qzxqzv": "submit_rejected_invalid.txt"})
    env = LinxiconEnvironment(site.client())
    env.start(Game("practice"))
    r = env.place("qzxqzv")
    assert (r.placement.outcome, r.placement.reason) == ("refused", "invalid")
    assert r.observation.placements_used == 1 and r.observation.board == ("twenty", "writing")


def test_linxicon_raises_when_the_game_disagrees_with_our_board():
    # The recorded answer to `write` says "won", but without `note` our Board has no Chain.
    site = RecordedSite(["twenty_writing/page_fresh.html"], {"write": "twenty_writing/submit_write.txt"})
    env = LinxiconEnvironment(site.client())
    env.start(Game("practice"))
    with pytest.raises(RulesMismatch):
        env.place("write")


def test_linxicon_replays_a_practice_round_through_retry():
    site = RecordedSite(["twenty_writing/page_fresh.html"], {})
    env = LinxiconEnvironment(site.client())
    assert env.start(Game("practice", replay_of="728606c8")).tl == "twenty"
    post, get = site.requests
    assert post.method == "POST" and b"roundId=728606c8" in post.content and get.method == "GET"
