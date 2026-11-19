"""Knowledge Base: one append-only dated file per agent (spec §6, issue #8).

Each line is one observation from a completed Game: a Pair Score
(`a`, `b` sorted, `score`, `linked` in that Game) or an invalid word, with
the Game's id, type and day. Opening with `before=d` hides Daily lines dated
d or later, so a Daily on day d sees the KB as it stood after day d−1.
Practice lines (a Warm-up Checkpoint's) are always read.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from linxicon_agent.agent.prompts import board_state
from linxicon_agent.env.environment import Observation
from linxicon_agent.env.rules import LINK_THRESHOLD
from linxicon_agent.trace.trace import stopped

PARTNERS = 5  # per queried word
RECENT = 8  # most recently Linked Side words queried for partners
HUBS = 10


def _visible(line: dict[str, Any], before: date | None) -> bool:
    """The date filter: Daily lines dated `before` or later are hidden."""
    return before is None or line["type"] != "daily" or date.fromisoformat(line["day"]) < before


@dataclass(frozen=True)
class KbHints:
    """The prompt's KB block (spec §5): known bridges, known partners per queried word, hub words."""

    bridges: list[str] = field(default_factory=list)
    partners: dict[str, list[str]] = field(default_factory=dict)
    hubs: list[str] = field(default_factory=list)

    def prompt(self) -> dict[str, Any]:
        return {"known_bridges": self.bridges, "known_partners": self.partners, "hub_words": self.hubs}

    def kind_of(self, word: str) -> str | None:
        """Which hint, if any, named `word` (bridge before partner before hub)."""
        if word in self.bridges:
            return "bridge"
        if any(word in ws for ws in self.partners.values()):
            return "partner"
        return "hub" if word in self.hubs else None


class KnowledgeBase:
    def __init__(self, path: Path | None, lines: list[dict[str, Any]], *, writable: bool,
                 before: date | None = None, games: set[str] | None = None) -> None:
        self.path, self.writable, self.before = path, writable, before
        self.enabled = path is not None  # off: every lookup is empty and nothing is written
        self._games = set(games or ())  # every recorded Game, whatever the date filter
        self._scores: dict[tuple[str, str], float] = {}
        self._invalid: set[str] = set()
        self._linked: dict[str, set[str]] = {}  # partners it was drawn Linked to in some Game
        self._linkable: dict[str, dict[str, float]] = {}  # partners scoring at least the threshold
        for line in lines:
            self._add(line)

    def _visible(self, line: dict[str, Any]) -> bool:
        return _visible(line, self.before)

    @classmethod
    def open(cls, path: Path, *, before: date | None = None, writable: bool = False) -> KnowledgeBase:
        lines = [json.loads(x) for x in path.read_text().splitlines() if x] if path.exists() else []
        return cls(path, lines, writable=writable, before=before, games={x["game"] for x in lines})

    @classmethod
    def off(cls) -> KnowledgeBase:
        return cls(None, [], writable=False)

    @classmethod
    def fork(cls, checkpoint: Path, path: Path, *, before: date | None = None,
             copy_before: date | None = None) -> KnowledgeBase:
        """A writable copy of `checkpoint` at `path` (Practice + Daily starts from Warm-up Checkpoint 25 this way).
        With `copy_before`, Daily lines dated that day or later are not copied."""
        if path.exists():
            raise FileExistsError(f"{path} already exists; a fork never overwrites a Knowledge Base")
        path.parent.mkdir(parents=True, exist_ok=True)
        if copy_before is None:
            shutil.copyfile(checkpoint, path)
        else:
            path.write_text("".join(x + "\n" for x in checkpoint.read_text().splitlines()
                                    if x and _visible(json.loads(x), copy_before)))
        return cls.open(path, before=before, writable=True)

    def has_game(self, game_id: str) -> bool:
        return game_id in self._games

    def _add(self, line: dict[str, Any]) -> None:
        if not self._visible(line):
            return
        if line["kind"] == "pair":
            a, b, score = line["a"], line["b"], line["score"]
            self._scores[(a, b)] = score
            for x, y in ((a, b), (b, a)):
                if score >= LINK_THRESHOLD:
                    self._linkable.setdefault(x, {})[y] = score
                else:
                    self._linkable.get(x, {}).pop(y, None)
            if line["linked"]:
                self._linked.setdefault(a, set()).add(b)
                self._linked.setdefault(b, set()).add(a)
        elif line["kind"] == "invalid":
            self._invalid.add(line["word"])

    def pair_score(self, a: str, b: str) -> float | None:
        return self._scores.get(tuple(sorted((a, b))))

    def known_partners(self, word: str, n: int) -> list[str]:
        """Up to n words known to score at least the Link threshold with `word`, strongest first."""
        partners = self._linkable.get(word, {})
        return sorted(partners, key=lambda w: (-partners[w], w))[:n]

    def hub_words(self, n: int) -> list[str]:
        """Up to n words with the most distinct drawn Links, most first (ties alphabetical)."""
        return sorted(self._linked, key=lambda w: (-len(self._linked[w]), w))[:n]

    def hints(self, obs: Observation) -> KbHints:
        """Hints for this Board, leaving out words on the Board or Refused in this Game."""
        if not self.enabled:
            return KbHints()
        state = board_state(obs)
        start, target = set(state["start_side"]), set(state["target_side"])
        skip = set(obs.board) | {p.word for p in obs.placements}
        bridges = sorted(w for w, ps in self._linkable.items()
                         if w not in skip and not start.isdisjoint(ps) and not target.isdisjoint(ps))
        linked = [p.word for p in obs.placements if p.outcome == "linked" and p.word in start | target]
        partners = {}
        for word in dict.fromkeys([obs.tl, obs.br, *linked[-RECENT:]]):
            if found := [w for w in self.known_partners(word, len(self._linkable)) if w not in skip][:PARTNERS]:
                partners[word] = found
        return KbHints(bridges, partners, [w for w in self.hub_words(len(self._linked)) if w not in skip][:HUBS])

    def is_invalid(self, word: str) -> bool:
        return word in self._invalid

    def record_game(self, events: list[dict[str, Any]], *, game_id: str, day: date) -> None:
        """Add a completed Game's Pair Scores and invalid words, from its Trace. A Game stopped by
        `CandidateExhausted` counts as completed (unsolved). A Game already recorded adds nothing;
        with the KB off, nothing is written."""
        if not self.enabled:
            return
        if not (any(e["event"] == "game_end" for e in events) or stopped(events)):
            raise ValueError("Only a completed Game (with game_end, or stopped) writes to the Knowledge Base")
        if not self.writable:
            raise PermissionError(f"{self.path} is open read-only")
        if self.has_game(game_id):
            return
        lines: list[dict[str, Any]] = [{"kind": "game"}]
        for e in events:
            if e["event"] != "placement":
                continue
            if e["outcome"] == "refused":
                if e["reason"] == "invalid":
                    lines.append({"kind": "invalid", "word": e["word"]})
                continue
            linked = {frozenset(x[:2]) for x in e["added"]}
            for w, score in e["scores"]:
                a, b = sorted((e["word"], w))
                lines.append({"kind": "pair", "a": a, "b": b, "score": score,
                              "linked": frozenset((a, b)) in linked})
        game_type = next(e["game"]["type"] for e in events if e["event"] == "game_start")
        lines = [{**x, "game": game_id, "type": game_type, "day": day.isoformat()} for x in lines]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            for line in lines:
                f.write(json.dumps(line) + "\n")
        for line in lines:
            self._add(line)
        self._games.add(game_id)
