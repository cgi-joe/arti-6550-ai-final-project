"""The local scorer, generator (N) (LLM Candidates, local p) and generator (P) (local Chain planner)."""

import json

import numpy as np
import pytest

from linxicon_agent.agent.loop import Agent, CandidateExhausted, play_game
from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.local.planner import Planner
from linxicon_agent.local.scorer import LocalScorer
from linxicon_agent.trace.trace import TraceWriter, read_trace
from tests.test_agent import RecordedModel, candidate

nltk_wordnet = pytest.importorskip("nltk.corpus").wordnet
try:
    nltk_wordnet.ensure_loaded()
except LookupError:
    pytest.skip("WordNet data not installed (run build-local-scorer)", allow_module_level=True)

# Made-up words, so WordNet relates none of them and only the vectors matter.
E1, E2, E3 = np.eye(3)
VECTORS = {
    "qtop": E1, "qbot": E2, "qoff": E3,
    "qmid": E1 + E2,              # cos 0.71 to qtop and qbot: a one-word bridge
    "qalt": E1 + E2 + 0.3 * E3,   # cos 0.69 to both: the second-best bridge
    "qnear": E1 + 0.2 * E3,       # Links to qtop only
}


@pytest.fixture
def scorer(tmp_path):
    words = list(VECTORS)
    m = np.stack([v / np.linalg.norm(v) for v in VECTORS.values()]).astype(np.float16)
    np.save(tmp_path / "vectors.npy", m)
    (tmp_path / "vocab.tsv").write_text("".join(f"{w}\t4.00\t1\n" for w in words))
    (tmp_path / "map.json").write_text(json.dumps({"model": "local/test", "x": [0.0, 0.4, 0.5],
                                                   "y": [0.01, 0.6, 0.99]}))
    return LocalScorer(tmp_path)


def test_scorer_clips_cosine_at_zero_and_maps_scores_by_step(scorer):
    assert scorer.cosine("qtop", "qbot") == 0.0
    assert scorer.score("qtop", "qmid") == pytest.approx(0.707, abs=1e-3)
    assert scorer.score("qtop", "unknownword") == 0.0
    assert [scorer.p_of(s) for s in (0.0, 0.39, 0.4, 0.45, 0.5, 0.9)] == [0.01, 0.01, 0.6, 0.6, 0.99, 0.99]


def test_planner_finds_the_shortest_chain_and_skips_excluded_words(scorer):
    planner = Planner(scorer)
    assert planner.plan(["qtop"], ["qbot"], [])[0] == ["qtop", "qmid", "qbot"]
    assert planner.plan(["qtop"], ["qbot"], ["qmid"])[0] == ["qtop", "qalt", "qbot"]
    assert planner.plan(["qtop"], ["qbot"], ["qmid", "qalt"]) is None


def test_generator_p_replans_around_a_refused_word_and_makes_no_model_call(tmp_path, scorer):
    env = FakeEnvironment("qtop", "qbot", {("qalt", "qtop"): 0.69, ("qalt", "qbot"): 0.69},
                          dictionary={"qalt", "qnear", "qoff"})
    model = RecordedModel()
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, TraceWriter(path, player="P", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(llm, generator="P", local=scorer), trace)
    assert result.status == "won"
    assert [p.word for p in result.placements] == ["qmid", "qalt"]
    assert [p.outcome for p in result.placements] == ["refused", "linked"]
    assert model.requests == []
    turns = [e for e in read_trace(path) if e["event"] == "turn"]
    assert [t["plan"]["chain"] for t in turns] == [["qtop", "qmid", "qbot"], ["qtop", "qalt", "qbot"]]
    assert all(t["generator"] == "P" and t["llm"]["cost_usd"] == 0 for t in turns)
    assert turns[0]["local"]["map_sha256"] == scorer.map.sha256


def test_generator_p_stops_when_no_chain_exists(tmp_path, scorer):
    env = FakeEnvironment("qtop", "qbot", {}, dictionary=set())
    with RecordedModel().client() as llm, TraceWriter(tmp_path / "t.jsonl", player="P", game=Game("practice")) as trace:
        with pytest.raises(CandidateExhausted):
            play_game(env, Game("practice"), Agent(llm, generator="P", local=scorer), trace)


def test_generator_n_places_the_candidate_the_local_scorer_values_most(tmp_path, scorer):
    words = ["qnear", "qoff", "qmid", "alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf"]
    model = RecordedModel({"candidates": [candidate(w, "qtop") for w in words]})
    env = FakeEnvironment("qtop", "qbot", {("qmid", "qtop"): 0.71, ("qmid", "qbot"): 0.71})
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, TraceWriter(path, player="N", game=Game("practice")) as trace:
        result = play_game(env, Game("practice"), Agent(llm, generator="N", local=scorer), trace)
    assert result.status == "won"
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["selected"] == "qmid" and turn["selection_reason"] == "best_value"
    mid = next(c for c in turn["candidates"] if c["word"] == "qmid")
    assert mid["p"] == {"qtop": 0.99, "qbot": 0.99}
    assert mid["local_score"]["qtop"] == pytest.approx(0.707, abs=1e-3)
    assert "jev" not in turn and turn["local"]["map_sha256"] == scorer.map.sha256


def test_generators_n_and_p_need_a_local_scorer():
    with pytest.raises(ValueError, match="local scorer"):
        Agent(object(), generator="N")


def test_planner_suggests_the_words_with_the_highest_value_toward_both_sides(scorer):
    planner = Planner(scorer)
    assert planner.suggest(["qtop"], ["qbot"], ["qtop", "qbot"], 3) == ["qmid", "qalt", "qnear"]
    assert planner.suggest(["qtop"], ["qbot"], ["qtop", "qbot", "qmid"], 1) == ["qalt"]


def test_generator_n_with_a_shortlist_shows_its_suggestions_and_traces_them(tmp_path, scorer):
    words = ["qnear", "qoff", "qmid", "alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf"]
    model = RecordedModel({"candidates": [candidate(w, "qtop") for w in words]})
    env = FakeEnvironment("qtop", "qbot", {("qmid", "qtop"): 0.71, ("qmid", "qbot"): 0.71})
    path = tmp_path / "trace.jsonl"
    with model.client() as llm, TraceWriter(path, player="N", game=Game("practice")) as trace:
        play_game(env, Game("practice"), Agent(llm, generator="N", local=scorer, shortlist=2), trace)
    state = json.loads(model.requests[0]["messages"][1]["content"].split("\n")[0])
    assert state["suggestions"]["words"] == ["qmid", "qalt"]
    turn = next(e for e in read_trace(path) if e["event"] == "turn")
    assert turn["suggestions"] == ["qmid", "qalt"]


def test_shortlist_is_for_generator_n_only(scorer):
    with pytest.raises(ValueError, match="shortlist is for generator N"):
        Agent(object(), generator="b", shortlist=5)


def test_shortlist_setting_is_checked():
    from linxicon_agent.runner import players
    players.check({"generator": "N", "shortlist": 20})
    for bad in ({"generator": "J", "shortlist": 20}, {"generator": "N", "shortlist": 0},
                {"generator": "N", "shortlist": 2.5}):
        with pytest.raises(ValueError, match="shortlist"):
            players.check(bad)


def test_wordnet_lookups_are_safe_from_parallel_players():
    # run-daily plays every Player at once; NLTK's WordNet reader is not thread-safe on its own.
    from concurrent.futures import ThreadPoolExecutor

    from linxicon_agent.local import scorer as local
    words = [w for w in nltk_wordnet.words() if w.isalpha()][::97][:300]

    def fresh():
        for f in (local.synsets, local.relations, local.related_words):
            f.cache_clear()
        nltk_wordnet._data_file_map.clear()

    fresh()
    serial = [local.related_words(w) for w in words]
    fresh()
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(local.related_words, words)) == serial
