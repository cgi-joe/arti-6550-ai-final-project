"""Resume: a Game left in progress on its cookie is rebuilt from the page and the Trace."""

import pytest
from helpers import RecordedSite, eviction_round_env

from linxicon_agent.adapter.client import LinxiconError
from linxicon_agent.env.environment import Game, LinxiconEnvironment
from linxicon_agent.trace.trace import TraceWriter, placements, read_trace

PAGE = "eviction_round/page_final.html"  # weapon/desire after its 12 Placements, still in progress


def play_with_trace(tmp_path, words):
    """Play the recorded round on the Fake with a Trace; return the Trace's events and the final Observation."""
    env, _ = eviction_round_env()
    path = tmp_path / "trace.jsonl"
    with TraceWriter(path, player="human", game=Game("practice")) as trace:
        obs = env.start(Game("practice"))
        trace.game_start(obs)
        for w in words:
            r = env.place(w)
            trace.placement(r)
            obs = r.observation
    return read_trace(path), obs


def resume(events):
    env = LinxiconEnvironment(RecordedSite([PAGE], {}).client())
    return env.resume(Game("practice"), placements(events))


def test_a_game_in_progress_resumes_with_the_board_the_player_left(tmp_path):
    _, words = eviction_round_env()
    events, left = play_with_trace(tmp_path, words[:4] + ["x"] + words[4:])  # a Refused Placement too
    obs, recovered = resume(events)
    assert obs == left
    assert obs.placements_used == 13 and recovered == ()


def test_a_placement_the_trace_missed_is_recovered_from_the_page(tmp_path):
    # A crash after the game took `army` but before the Trace line was written.
    _, words = eviction_round_env()
    events, _ = play_with_trace(tmp_path, words[:-1])
    _, left = play_with_trace(tmp_path / "full", words)
    obs, recovered = resume(events)
    assert obs.board == left.board and set(obs.links) == set(left.links)
    assert obs.placements_used == 12
    (r,) = recovered
    p = r.placement
    assert (p.n, p.word, p.outcome) == (12, "army", "linked")
    assert {w for w, _ in p.scores} == {x.b for x in left.links if x.a == "army"}


def test_a_trace_that_disagrees_with_the_page_is_not_resumed(tmp_path):
    _, words = eviction_round_env()
    events, _ = play_with_trace(tmp_path, ["navy"] + words)
    with pytest.raises(LinxiconError, match="navy"):
        resume(events)


def test_a_finished_game_is_not_resumed(tmp_path):
    env = LinxiconEnvironment(RecordedSite(["practice_page_won.html"], {}).client())
    with pytest.raises(LinxiconError, match="won"):
        env.resume(Game("practice"), [])
