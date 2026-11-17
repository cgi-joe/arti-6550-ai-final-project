import json
from pathlib import Path

from linxicon_agent.adapter.client import GameState
from linxicon_agent.adapter.seroval import extract_page_state
from linxicon_agent.env.rules import Link, prune_links


def test_a_stronger_new_link_evicts_one_outside_both_words_top_5():
    # x keeps x1..x5 over x-y; y still keeps x-y as its 5th Link.
    old = [Link(f"x{i}", "x", 0.9) for i in range(1, 6)] + [Link(f"y{i}", "y", 0.9) for i in range(1, 5)]
    old.append(Link("x", "y", 0.45))
    links, evicted = prune_links(old, [Link("y5", "y", 0.9)])
    assert evicted == [Link("x", "y", 0.45)]
    assert Link("y5", "y", 0.9) in links and len(links) == 10


def test_scores_below_the_threshold_are_not_links():
    links, evicted = prune_links([], [Link("a", "b", 0.3994), Link("a", "c", 0.3995)])
    assert links == [Link("a", "c", 0.3995)] and evicted == []


FIXTURES = Path(__file__).parent / "fixtures" / "linxicon"


def replay(name: str) -> tuple[list[Link], list[Link]]:
    """Run a recorded round's Placement scores through prune_links."""
    links: list[Link] = []
    evicted: list[Link] = []
    for s in json.loads((FIXTURES / name).read_text()):
        if s["kind"] == "updated":
            links, out = prune_links(links, [Link(s["word"], w, score) for w, score in s["scores"]])
            evicted += out
    return links, evicted


def as_drawn(links):
    return {(frozenset((x.a, x.b)), x.score) for x in links}


def drawn(page: str):
    final = GameState.from_page(extract_page_state((FIXTURES / page).read_text()))
    return {(frozenset((c.a, c.b)), c.score) for c in final.connections}


def test_replaying_a_recorded_round_gives_the_links_the_server_drew():
    links, _ = replay("twenty_writing/lost_round_submits.json")
    assert as_drawn(links) == drawn("practice_page_lost.html")


def test_replaying_a_round_with_an_eviction_gives_the_links_the_server_drew():
    # force-soldier (0.41) is outside both words' top 5 once army is placed.
    links, evicted = replay("eviction_round/submits.json")
    assert [(x.a, x.b) for x in evicted] == [("soldier", "force")]
    assert as_drawn(links) == drawn("eviction_round/page_final.html")
