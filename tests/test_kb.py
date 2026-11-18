"""The Knowledge Base store: one append-only dated file per agent (spec §6, issue #8)."""

from datetime import date

import pytest

from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.kb.store import KnowledgeBase
from linxicon_agent.trace.trace import TraceWriter, read_trace

DAY1, DAY2 = date(2026, 11, 18), date(2026, 11, 19)


def played(tmp_path, words, scores, *, tl="twenty", br="writing", dictionary=None, finish=True, game="daily"):
    """The Trace events of a game that places `words` on the Fake (without `game_end` if not `finish`)."""
    env = FakeEnvironment(tl, br, scores, dictionary=dictionary)
    path = tmp_path / f"trace-{len(list(tmp_path.glob('trace-*')))}.jsonl"
    with TraceWriter(path, player="J", game=Game(game)) as trace:
        obs = env.start(Game(game))
        trace.game_start(obs)
        for word in words:
            result = env.place(word)
            trace.placement(result)
            obs = result.observation
        if finish:
            trace.game_end(obs)
    return read_trace(path)


def test_a_completed_game_s_pair_scores_and_invalid_words_are_read_the_next_day(tmp_path):
    events = played(tmp_path, ["note", "xqzt"], {("note", "twenty"): 0.6, ("note", "writing"): 0.2},
                    dictionary={"note"})
    kb = KnowledgeBase.open(tmp_path / "kb.jsonl", writable=True)
    kb.record_game(events, game_id="daily-1010", day=DAY1)

    later = KnowledgeBase.open(tmp_path / "kb.jsonl", before=DAY2)
    assert later.pair_score("twenty", "note") == 0.6
    assert later.pair_score("note", "writing") == 0.2
    assert later.pair_score("note", "pen") is None
    assert later.is_invalid("xqzt")
    assert not later.is_invalid("note")


def test_a_daily_reads_nothing_written_on_its_own_day(tmp_path):
    kb = KnowledgeBase.open(tmp_path / "kb.jsonl", writable=True)
    kb.record_game(played(tmp_path, ["note"], {("note", "twenty"): 0.6}), game_id="daily-1010", day=DAY1)

    assert KnowledgeBase.open(tmp_path / "kb.jsonl", before=DAY1).pair_score("note", "twenty") is None
    assert KnowledgeBase.open(tmp_path / "kb.jsonl").pair_score("note", "twenty") == 0.6  # Practice: no filter


def test_the_kb_that_wrote_a_daily_does_not_read_it_the_same_day(tmp_path):
    kb = KnowledgeBase.open(tmp_path / "kb.jsonl", before=DAY1, writable=True)
    kb.record_game(played(tmp_path, ["note", "xqzt"], {("note", "twenty"): 0.6}, dictionary={"note"}),
                   game_id="daily-1010", day=DAY1)

    assert kb.pair_score("note", "twenty") is None
    assert not kb.is_invalid("xqzt")
    assert kb.has_game("daily-1010")


def test_a_checkpoint_finished_on_a_daily_s_own_day_is_read_in_full(tmp_path):
    checkpoint = tmp_path / "checkpoint-25.jsonl"
    KnowledgeBase.open(checkpoint, writable=True).record_game(
        played(tmp_path, ["note"], {("note", "twenty"): 0.6}, game="practice"), game_id="practice-25", day=DAY1)

    assert KnowledgeBase.open(checkpoint, before=DAY1).pair_score("note", "twenty") == 0.6
    assert KnowledgeBase.fork(checkpoint, tmp_path / "fork.jsonl", before=DAY1).pair_score("note", "twenty") == 0.6


def test_an_unfinished_game_writes_nothing(tmp_path):
    kb = KnowledgeBase.open(tmp_path / "kb.jsonl", writable=True)
    with pytest.raises(ValueError, match="completed"):
        kb.record_game(played(tmp_path, ["note"], {("note", "twenty"): 0.6}, finish=False),
                       game_id="daily-1010", day=DAY1)

    assert not (tmp_path / "kb.jsonl").exists()
    assert kb.pair_score("note", "twenty") is None


def test_a_read_only_kb_refuses_writes(tmp_path):
    kb = KnowledgeBase.open(tmp_path / "kb.jsonl")
    with pytest.raises(PermissionError):
        kb.record_game(played(tmp_path, ["note"], {("note", "twenty"): 0.6}), game_id="practice-1", day=DAY1)
    assert not (tmp_path / "kb.jsonl").exists()


def test_recording_the_same_game_twice_adds_nothing(tmp_path):
    events = played(tmp_path, ["note"], {("note", "twenty"): 0.6})
    kb = KnowledgeBase.open(tmp_path / "kb.jsonl", writable=True)
    kb.record_game(events, game_id="daily-1010", day=DAY1)
    kb.record_game(events, game_id="daily-1010", day=DAY1)  # e.g. a re-run after a crash between game_end and write

    assert len((tmp_path / "kb.jsonl").read_text().splitlines()) == 3  # the Game, note vs twenty, note vs writing
    assert KnowledgeBase.open(tmp_path / "kb.jsonl", writable=True).has_game("daily-1010")


def test_known_partners_are_linkable_words_strongest_first_and_hubs_have_the_most_links(tmp_path):
    kb = KnowledgeBase.open(tmp_path / "kb.jsonl", writable=True)
    kb.record_game(played(tmp_path, ["twenty", "note", "pen", "writing", "letter"], {
        ("note", "twenty"): 0.5, ("pen", "writing"): 0.7, ("pen", "note"): 0.45,
        ("letter", "writing"): 0.8, ("letter", "note"): 0.6, ("letter", "pen"): 0.39,
    }, tl="weapon", br="desire"), game_id="practice-1", day=DAY1)
    kb.record_game(played(tmp_path, ["essay"], {("essay", "letter"): 0.55, ("essay", "story"): 0.9},
                          tl="letter", br="story"), game_id="practice-2", day=DAY1)

    assert kb.known_partners("letter", 5) == ["writing", "note", "essay"]  # pen's 0.39 is below the threshold
    assert kb.known_partners("letter", 2) == ["writing", "note"]
    assert kb.known_partners("unseen", 5) == []
    # Links drawn: note–twenty, pen–writing, pen–note, letter–writing, letter–note, essay–letter, essay–story
    assert kb.hub_words(3) == ["letter", "note", "essay"]  # ties broken alphabetically


def test_the_four_conditions_follow_the_kb_table(tmp_path):
    """off: nothing read or written. Daily-learned: empty, writes. Practice-frozen: Checkpoint 25, no writes.
    Practice + Daily: a copy of Checkpoint 25, writes to the copy only."""
    checkpoint = tmp_path / "checkpoint-25.jsonl"
    KnowledgeBase.open(checkpoint, writable=True).record_game(
        played(tmp_path, ["note"], {("note", "twenty"): 0.6}, game="practice"), game_id="practice-1", day=DAY1)
    conditions = {
        "off": KnowledgeBase.off(),
        "daily-learned": KnowledgeBase.open(tmp_path / "learned.jsonl", before=DAY2, writable=True),
        "practice-frozen": KnowledgeBase.open(checkpoint, before=DAY2),
        "practice+daily": KnowledgeBase.fork(checkpoint, tmp_path / "fork.jsonl", before=DAY2),
    }
    assert [kb.enabled for kb in conditions.values()] == [False, True, True, True]
    assert [kb.pair_score("note", "twenty") for kb in conditions.values()] == [None, None, 0.6, 0.6]

    daily = played(tmp_path, ["pen"], {("pen", "writing"): 0.7})
    for name, kb in conditions.items():
        if name != "practice-frozen":
            kb.record_game(daily, game_id="daily-1011", day=DAY2)
    after = {name: KnowledgeBase.open(path, before=date(2026, 11, 20)) for name, path in [
        ("daily-learned", tmp_path / "learned.jsonl"), ("practice-frozen", checkpoint),
        ("practice+daily", tmp_path / "fork.jsonl")]}
    assert {name: kb.pair_score("pen", "writing") for name, kb in after.items()} == {
        "daily-learned": 0.7, "practice-frozen": None, "practice+daily": 0.7}
    assert after["practice+daily"].pair_score("note", "twenty") == 0.6
    assert after["daily-learned"].pair_score("note", "twenty") is None
    assert sorted(p.name for p in tmp_path.glob("*.jsonl") if not p.name.startswith("trace")) == [
        "checkpoint-25.jsonl", "fork.jsonl", "learned.jsonl"]  # off wrote nowhere


def test_a_fork_never_overwrites_an_existing_kb(tmp_path):
    (tmp_path / "fork.jsonl").write_text("")
    with pytest.raises(FileExistsError):
        KnowledgeBase.fork(tmp_path / "checkpoint-25.jsonl", tmp_path / "fork.jsonl")


def test_hints_name_known_bridges_partners_and_hubs_but_no_board_or_refused_words(tmp_path):
    kb = KnowledgeBase.open(tmp_path / "kb.jsonl", writable=True)
    kb.record_game(played(tmp_path, ["twenty", "writing", "note", "pen", "letter", "story"], {
        ("note", "twenty"): 0.5, ("note", "writing"): 0.45, ("pen", "writing"): 0.7, ("pen", "note"): 0.41,
        ("letter", "note"): 0.6, ("story", "writing"): 0.5,
    }, tl="weapon", br="desire"), game_id="practice-1", day=DAY1)
    env = FakeEnvironment("twenty", "writing", {("score", "twenty"): 0.5}, dictionary={"score"})
    env.start(Game("practice"))
    env.place("score")
    obs = env.place("pen").observation  # Refused today

    hints = kb.hints(obs)
    assert hints.bridges == ["note"]  # Links to twenty (Start Side) and to writing (Target Side)
    assert hints.partners == {"twenty": ["note"], "writing": ["story", "note"]}  # pen dropped: Refused
    assert hints.hubs == ["note", "letter", "story"]  # twenty and writing are on the Board, pen Refused
    assert [hints.kind_of(w) for w in ["note", "story", "letter", "essay"]] == ["bridge", "partner", "hub", None]


def test_partners_are_asked_for_the_start_target_and_eight_latest_linked_side_words(tmp_path):
    words = [f"w{chr(97 + i)}x" for i in range(10)]  # wax, wbx, ...: a Chain growing from twenty
    kb = KnowledgeBase.open(tmp_path / "kb.jsonl", writable=True)
    kb.record_game(played(tmp_path, ["twenty", *words, "zzz"], {("zzz", w): 0.5 for w in [*words, "twenty"]},
                          tl="weapon", br="desire"), game_id="practice-1", day=DAY1)
    env = FakeEnvironment("twenty", "writing", {(w, prev): 0.5 for w, prev in zip(words, ["twenty", *words])})
    env.start(Game("practice"))
    for w in words:
        obs = env.place(w).observation

    assert list(kb.hints(obs).partners) == ["twenty", *words[2:]]  # writing has no known partners


def test_an_off_kb_gives_no_hints(tmp_path):
    env = FakeEnvironment("twenty", "writing", {})
    hints = KnowledgeBase.off().hints(env.start(Game("practice")))
    assert (hints.bridges, hints.partners, hints.hubs) == ([], {}, [])
