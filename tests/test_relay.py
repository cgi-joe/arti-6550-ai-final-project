"""The CLI relay: a human plays through the Environment, and the Trace records it."""

from helpers import RecordedSite, eviction_round_env

from linxicon_agent.env.environment import FakeEnvironment, Game, LinxiconEnvironment
from linxicon_agent.runner.relay import play
from linxicon_agent.trace.trace import TraceWriter, board_at, placements, read_trace

SCORES = {("note", "twenty"): 0.6, ("note", "writing"): 0.3235520246102299,
          ("write", "writing"): 0.7657854989291563, ("note", "write"): 0.4400633080777432}


def scripted(*words):
    """A human who types `words` in order, then closes the terminal (None)."""
    typed = iter(words)
    return lambda obs: next(typed, None)


def relay(env, path, words, **kwargs):
    shown, placed = [], []
    with TraceWriter(path, player="human", game=Game("practice")) as trace:
        obs = play(env, Game("practice"), trace, scripted(*words), shown.append,
                   on_placement=placed.append, **kwargs)
    return obs, read_trace(path), "\n".join(shown), placed


def test_a_human_plays_a_game_to_the_end_and_the_trace_records_it(tmp_path):
    env = FakeEnvironment("twenty", "writing", SCORES)
    obs, events, shown, placed = relay(env, tmp_path / "t.jsonl", ["Note", "", "note", "write", "pen"])
    assert obs.status == "won" and obs.chain == ("twenty", "note", "write", "writing")
    assert [e["event"] for e in events] == ["game_start", "placement", "placement", "placement", "game_end"]
    assert [(p.word, p.outcome) for p in placements(events)] == [
        ("note", "linked"), ("note", "refused"), ("write", "linked")]  # a blank line is not a Placement
    assert events[-1]["chain"] == ["twenty", "note", "write", "writing"]
    assert [r.placement.word for r in placed] == ["note", "note", "write"]
    assert "won" in shown and "twenty" in shown and "writing" in shown


def test_closing_the_relay_mid_game_leaves_it_resumable(tmp_path):
    env = FakeEnvironment("twenty", "writing", SCORES)
    obs, events, _, _ = relay(env, tmp_path / "t.jsonl", ["note"])
    assert obs.status == "in_progress" and obs.placements_used == 1
    assert [e["event"] for e in events] == ["game_start", "placement"]  # no game_end


def test_a_resumed_game_continues_its_trace(tmp_path):
    # The weapon/desire round, left after its 12 Placements; the Trace missed the last one.
    fake, words = eviction_round_env()
    path = tmp_path / "t.jsonl"
    with TraceWriter(path, player="human", game=Game("practice")) as trace:
        play(fake, Game("practice"), trace, scripted(*words[:-1]), print)
    env = LinxiconEnvironment(RecordedSite(["eviction_round/page_final.html"], {}).client())
    obs, events, shown, _ = relay(env, path, [], history=placements(read_trace(path)))
    assert obs.placements_used == 12
    assert [e["event"] for e in events][-3:] == ["incident", "incident", "placement"]
    assert [e["error"] for e in events if e["event"] == "incident"] == ["resumed", "recovered"]
    assert board_at(events, 12)[0] == obs.board  # the recovered Placement is in the Trace
    assert "army" in shown
