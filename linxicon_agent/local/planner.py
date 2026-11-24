"""Generator (P)'s search: the shortest Chain from the Start Side to the Target Side through words the local
scorer expects to Link (docs/local-scorer.md).

Breadth-first over a graph of common WordNet words (zipf frequency ≥ 2): an edge joins two words whose
local p is at least `min_p`, by Numberbatch cosine or a WordNet relation. Each turn replans from the
current Board, so a Refused or Unlinked word just reroutes the next search.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from linxicon_agent.agent.value import LAMBDA
from linxicon_agent.local.scorer import LocalScorer, related_words

SUGGEST_ZIPF = 3.0  # suggestions are common words only

# (min p, min zipf) tried in order until a Chain is found: strict and common first.
RELAXATIONS = ((0.9, 3.0), (0.6, 3.0), (0.9, 2.0), (0.6, 2.0))
CHUNK = 512  # frontier words per matrix product
MAX_DEPTH = 6  # intermediate words; a longer Chain means the search gives up at this relaxation


class Planner:
    def __init__(self, scorer: LocalScorer) -> None:
        self.scorer = scorer
        ids = np.nonzero(scorer.in_wordnet & (scorer.zipf >= min(z for _, z in RELAXATIONS)))[0]
        self.words = [scorer.words[i] for i in ids]
        self.zipf = scorer.zipf[ids]
        self.matrix = np.asarray(scorer.vectors[ids], dtype=np.float32)
        self.local = {w: j for j, w in enumerate(self.words)}

    def _vectors(self, words: list[str]) -> np.ndarray:
        dim = self.matrix.shape[1]
        return np.stack([v if (v := self.scorer.vector(w)) is not None else np.zeros(dim, np.float32)
                         for w in words])

    def _neighbours(self, words: list[str], min_p: float, min_zipf: float) -> list[list[str]]:
        """Each word's graph neighbours at p ≥ `min_p`, highest p first."""
        out = []
        for start in range(0, len(words), CHUNK):
            chunk = words[start:start + CHUNK]
            p = self.scorer.p_of(self._vectors(chunk) @ self.matrix.T)
            ok = (p >= min_p) & (self.zipf >= min_zipf)
            for row, pr, word in zip(ok, p, chunk):
                found = {self.words[j]: float(pr[j]) for j in np.nonzero(row)[0]}
                for other, s in related_words(word).items():
                    j = self.local.get(other)
                    if j is not None and self.zipf[j] >= min_zipf and (q := self.scorer.p_of(s)) >= min_p:
                        found[other] = max(found.get(other, 0.0), q)
                found.pop(word, None)
                out.append(sorted(found, key=lambda w: -found[w]))
        return out

    def _reaches(self, words: list[str], goals: list[str], min_p: float) -> list[str | None]:
        """For each word, the goal it most likely Links to if that p is ≥ `min_p` (WordNet relations are
        symmetric, so a goal's related words stand in for the word's)."""
        by_cosine = self.scorer.p_of(self._vectors(words) @ self._vectors(goals).T)
        related = [related_words(g) for g in goals]
        by_wordnet = self.scorer.p_of(np.array([[r.get(w, 0.0) for r in related] for w in words]))
        p = np.maximum(by_cosine, by_wordnet)
        best = p.argmax(axis=1)
        return [goals[j] if p[i, j] >= min_p else None for i, j in enumerate(best)]

    def path(self, sources: Iterable[str], goals: Iterable[str], exclude: Iterable[str], *,
             min_p: float, min_zipf: float) -> list[str] | None:
        """[source, w1, …, goal]: the fewest new words joining a source to a goal, or None."""
        goals, blocked = list(goals), set(exclude)
        prev: dict[str, str | None] = {s: None for s in sources}
        frontier = list(prev)
        for _ in range(MAX_DEPTH + 1):
            for word, goal in zip(frontier, self._reaches(frontier, goals, min_p)):
                if goal is not None and prev[word] is not None:
                    chain = [goal, word]
                    while (word := prev[word]) is not None:
                        chain.append(word)
                    return chain[::-1]
            nxt = []
            for word, near in zip(frontier, self._neighbours(frontier, min_p, min_zipf)):
                for other in near:
                    if other not in prev and other not in blocked:
                        prev[other] = word
                        nxt.append(other)
            if not nxt:
                return None
            frontier = nxt
        return None

    def plan(self, sources: Iterable[str], goals: Iterable[str],
             exclude: Iterable[str]) -> tuple[list[str], float, float] | None:
        """The first Chain found through `RELAXATIONS`, with the (min p, min zipf) that found it."""
        sources, goals, exclude = list(sources), list(goals), set(exclude)
        for min_p, min_zipf in RELAXATIONS:
            if chain := self.path(sources, goals, exclude, min_p=min_p, min_zipf=min_zipf):
                return chain, min_p, min_zipf
        return None

    def _side_p(self, side: list[str]) -> tuple[np.ndarray, np.ndarray]:
        """For every graph word: (P, m) toward `side`, the chance of at least one Link and the best single p."""
        p = self.scorer.p_of(self._vectors(side) @ self.matrix.T)
        for row, word in zip(p, side):
            for other, s in related_words(word).items():
                if (j := self.local.get(other)) is not None:
                    row[j] = max(row[j], self.scorer.p_of(s))
        return 1 - np.prod(1 - p, axis=0), p.max(axis=0)

    def suggest(self, start_side: list[str], target_side: list[str], exclude: Iterable[str], k: int,
                lam: float = LAMBDA) -> list[str]:
        """(N)'s shortlist: the `k` common graph words with the highest V toward the two Sides, the same V
        (c), (J) and (N) rank Candidates by. Words that Link both Sides come first, then each Side's best."""
        ps, ms = self._side_p(start_side)
        pt, mt = self._side_p(target_side)
        v = ps * pt + lam * (ps * mt + pt * ms)
        v[self.zipf < SUGGEST_ZIPF] = -1
        for word in exclude:
            if (j := self.local.get(word)) is not None:
                v[j] = -1
        top = np.argsort(-v, kind="stable")[:k]
        return [self.words[j] for j in top if v[j] >= 0]
