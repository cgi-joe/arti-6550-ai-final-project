"""The game's own scoring function, via the stateless `update-semantics` call.

**Offline only.** Players never see this (spec §1, human-equal access). It is
for analysis, the smoke test, and a possible offline replica.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path

from linxicon_agent.adapter.client import LinxiconClient, LinxiconError, ServerFunctionError

MAX_BOARD = 49  # server limit: "A board can contain at most 49 words"
_UNPLAYABLE = re.compile(r'^"([a-z]+)" (?:not found in dictionary|is not allowed)\.$')


def _key(a: str, b: str) -> str:
    return "|".join(sorted((a, b)))  # Pair Scores are symmetric


class Oracle:
    def __init__(self, client: LinxiconClient, cache: Path | None = None) -> None:
        """`cache`, if given, is a JSON file of known scores, read now and rewritten after every call."""
        self.client = client
        self.cache = cache
        self.known: dict[str, float] = {}
        self.unplayable: set[str] = set()
        if cache and cache.exists():
            saved = json.loads(cache.read_text())
            self.known, self.unplayable = saved["scores"], set(saved["unplayable"])

    def _save(self) -> None:
        if self.cache:
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            self.cache.write_text(json.dumps({"unplayable": sorted(self.unplayable), "scores": self.known}))

    def scores(self, word: str, others: Iterable[str]) -> dict[str, float]:
        """Pair Score of `word` against each of `others`.

        Words the game's dictionary rejects are dropped from the result and
        remembered in `unplayable`. Raises if `word` itself is unplayable.
        """
        wanted = [w for w in dict.fromkeys(others) if w != word and w not in self.unplayable]
        pending = [w for w in wanted if _key(word, w) not in self.known]
        while pending:
            batch, pending = pending[:MAX_BOARD], pending[MAX_BOARD:]
            try:
                edges = self.client.call("update-semantics", batch, word)
            except ServerFunctionError as e:
                m = _UNPLAYABLE.match(e.message)
                if not m or m.group(1) == word or m.group(1) not in batch:
                    raise
                self.unplayable.add(m.group(1))
                self._save()
                pending = [w for w in batch if w != m.group(1)] + pending
                continue
            if not isinstance(edges, list):
                raise LinxiconError(f"unexpected update-semantics response: {edges!r}")
            for e in edges:
                self.known[_key(e["from"].removeprefix("node-"), e["to"].removeprefix("node-"))] = e["score"]
            self._save()
        return {w: self.known[_key(word, w)] for w in wanted if w not in self.unplayable}
