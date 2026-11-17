from linxicon_agent.adapter.smoke import Smoke


class FakeOracle:
    def __init__(self, links):
        self.links, self.calls = links, []

    def scores(self, word, others):
        others = [o for o in others if o != word]
        self.calls.append((word, others))
        return {o: 0.5 if (word, o) in self.links or (o, word) in self.links else 0.1 for o in others}


def smoke_with(vocab, links):
    s = Smoke.__new__(Smoke)  # no network: only the search is under test
    s.vocab, s.oracle = vocab, FakeOracle(links)
    return s


def test_bridge_search_meets_in_the_middle():
    links = {("tl", "a"), ("a", "b"), ("b", "c"), ("c", "br"), ("tl", "z")}
    s = smoke_with(["a", "b", "c", "z", "q"], links)
    assert s.find_bridge("tl", "br", min_neighbours=1) == ["a", "b", "c"]


def test_bridge_search_gives_up_when_sides_never_meet():
    links = {("tl", "a"), ("br", "z")}
    assert smoke_with(["a", "z", "q"], links).find_bridge("tl", "br", min_neighbours=1) is None


def test_bridge_search_gives_up_at_once_on_an_isolated_end():
    s = smoke_with(["a", "b", "c"], {("br", "a"), ("br", "b")})
    assert s.find_bridge("tl", "br", min_neighbours=1) is None
    assert [w for w, _ in s.oracle.calls] == ["tl"]


def test_bridge_search_probes_the_two_frontiers_before_expanding_further():
    links = {("tl", "a"), ("a", "b"), ("b", "br")}
    s = smoke_with(["a", "b", "q"], links)
    assert s.find_bridge("tl", "br", min_neighbours=1) == ["a", "b"]
    # one full expansion per end, then a single cheap probe of a against {b}
    assert s.oracle.calls[-1] == ("a", ["b"])
    assert len(s.oracle.calls) == 3
