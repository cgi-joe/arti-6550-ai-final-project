"""Linxicon's Board rules, computed locally the way the game's own client does.

Ported from the production bundle (`datetime-*.js`, function `us`; constants
from `constants-*.js`), read 2026-11-17. See spec §2 and
`docs/research/linxicon-link-rules.md` on branch `research/linxicon-link-rules`.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from itertools import pairwise

LINK_THRESHOLD = 0.3995
TOP_LINKS = 5  # each word keeps its strongest few Links
BOARD_CAP = 50  # Board words, start and target included
WORD_RE = re.compile(r"^[a-z]{3,15}$")


@dataclass(frozen=True)
class Link:
    a: str  # the word placed later
    b: str
    score: float

    def joins(self, word: str) -> bool:
        return word in (self.a, self.b)


def prune_links(old: list[Link], new: list[Link]) -> tuple[list[Link], list[Link]]:
    """Apply the top-5 rule to the Board's Links plus a Placement's new scores.

    `old` is the Board's current Links in the order this function last
    returned them, `new` the Placement's scores in the server's order. A Link
    survives if it is among the `TOP_LINKS` strongest for either of its words;
    ties go to the earlier Link. Returns (Links, evicted), where evicted are
    the `old` Links that did not survive. The order of the returned Links
    decides later ties and, past `BFS_LINKS`, the Chain. Words are visited
    with each Link's pair in alphabetical order, as the game stores Links
    (`id: "a-b"`). The server's own Link order still differs on recorded
    pages, so ties at equal scores may not match the game (issue #34).
    """
    qualifying = [x for x in [*old, *new] if x.score >= LINK_THRESHOLD]
    words = list(dict.fromkeys(w for x in qualifying for w in sorted((x.a, x.b))))
    kept: list[Link] = []
    for w in words:
        top = sorted((x for x in qualifying if x.joins(w)), key=lambda x: -x.score)[:TOP_LINKS]
        kept.extend(x for x in top if x not in kept)
    return kept, [x for x in old if x not in kept]


BFS_LINKS = 50  # past this many Links, the game's client stops weighing paths by score


def find_chain(links: list[Link], tl: str, br: str) -> tuple[str, ...] | None:
    """The Chain from tl to br, as the game's client picks it (`_e`). None if the
    two Sides are not joined.

    Up to `BFS_LINKS` Links: of the shortest paths, the one with the highest
    total score. Past that: the first path a breadth-first search finds, its
    neighbours in Link order, whatever the scores. `links` must be in the order
    `prune_links` returns them.
    """
    adjacent: dict[str, dict[str, float]] = {}
    for x in links:
        adjacent.setdefault(x.a, {})[x.b] = x.score
        adjacent.setdefault(x.b, {})[x.a] = x.score
    if len(links) > BFS_LINKS:
        return _first_path(adjacent, tl, br)
    # Breadth-first, keeping every shortest path to each word.
    paths: dict[str, list[tuple[str, ...]]] = {tl: [(tl,)]}
    layer = [tl]
    while layer and br not in paths:
        reached: dict[str, list[tuple[str, ...]]] = {}
        for w in layer:
            for v in adjacent.get(w, {}):
                if v not in paths:
                    reached.setdefault(v, []).extend(p + (v,) for p in paths[w])
        paths.update(reached)
        layer = list(reached)
    if br not in paths:
        return None

    def total(path: tuple[str, ...]) -> float:
        return sum(adjacent[a][b] for a, b in pairwise(path))

    return max(paths[br], key=total)


def _first_path(adjacent: dict[str, dict[str, float]], tl: str, br: str) -> tuple[str, ...] | None:
    """The client's breadth-first search: a queue of paths, a word marked seen when dequeued."""
    queue: deque[tuple[str, ...]] = deque([(tl,)])
    seen: set[str] = set()
    while queue:
        path = queue.popleft()
        if path[-1] == br:
            return path
        seen.add(path[-1])
        queue.extend(path + (v,) for v in adjacent.get(path[-1], {}) if v not in seen)
    return None
