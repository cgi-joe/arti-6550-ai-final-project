"""The Environment a Player plays through (spec §3).

`start(game) -> Observation` and `place(word) -> PlacementResult`. The Board's
Links, the Chain and the Placement Budget are kept here, with the game's own
rules (`rules.py`), so every Player sees exactly what a human would see.
`LinxiconEnvironment` plays the live site; `FakeEnvironment` plays offline
from a table of Pair Scores, for tests.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from linxicon_agent.adapter.client import (
    Connection,
    GameState,
    LinxiconClient,
    LinxiconError,
)
from linxicon_agent.env.rules import BOARD_CAP, WORD_RE, Link, find_chain, prune_links

GameType = Literal["daily", "practice"]
Outcome = Literal["refused", "unlinked", "linked"]
RefusedReason = Literal["invalid", "duplicate"]
Status = Literal["in_progress", "won", "budget-lost", "game-cap-lost"]


@dataclass(frozen=True)
class Game:
    type: GameType
    pair: tuple[str, str] | None = None  # Practice: replay this (tl, br) on the cookie that holds it


@dataclass(frozen=True)
class Placement:
    n: int  # 1-based count of Placements in this game, Refused included
    word: str
    outcome: Outcome
    reason: RefusedReason | None = None
    scores: tuple[tuple[str, float], ...] = ()  # vs every Board word, sub-threshold included


@dataclass(frozen=True)
class Observation:
    tl: str  # start word
    br: str  # target word
    board: tuple[str, ...]  # every Board word, pair first, in placement order
    links: tuple[Link, ...]  # after top-5 pruning, as drawn
    placements: tuple[Placement, ...]
    placements_used: int
    placements_left: int
    status: Status
    chain: tuple[str, ...] | None  # start to target, when won


@dataclass(frozen=True)
class PlacementResult:
    placement: Placement
    added: tuple[Link, ...]  # this Placement's Links that survived pruning
    evicted: tuple[Link, ...]  # older Links this Placement removed (for the Trace)
    observation: Observation


class GameOver(Exception):
    """A Placement was attempted after the game ended."""


class RulesMismatch(Exception):
    """Our Board disagrees with the game's own status: the local rules are wrong."""


_SERVER_STATUS = {"in_progress": "in_progress", "budget-lost": "in_progress", "won": "won", "game-cap-lost": "lost"}


class Environment(Protocol):
    def start(self, game: Game) -> Observation: ...

    def place(self, word: str) -> PlacementResult: ...

    def resume(self, game: Game, history: Sequence[Placement]) -> tuple[Observation, tuple[PlacementResult, ...]]:
        """Pick up a Game left in progress, given the Placements its Trace holds;
        also returns any Placements the game took that the Trace missed."""
        ...


@dataclass(frozen=True)
class _Submitted:
    """A backend's answer to one Placement."""

    scores: tuple[tuple[str, float], ...] = ()
    refused: RefusedReason | None = None
    status: str | None = None  # the game's own status, if the backend reports one


class _BoardEnvironment:
    """Board bookkeeping shared by every backend; subclasses talk to the game."""

    def __init__(self, budget: int) -> None:
        self.budget = budget

    def _begin(self, game: Game) -> tuple[str, str]:
        raise NotImplementedError

    def _submit(self, word: str) -> _Submitted:
        raise NotImplementedError

    def start(self, game: Game) -> Observation:
        self._reset(*self._begin(game))
        return self.observation()

    def _reset(self, tl: str, br: str) -> None:
        self.tl, self.br = tl, br
        self.board: list[str] = [tl, br]
        self.links: list[Link] = []
        self.placements: list[Placement] = []
        self.status: Status = "in_progress"
        self.chain: tuple[str, ...] | None = None

    def observation(self) -> Observation:
        used = len(self.placements)
        return Observation(self.tl, self.br, tuple(self.board), tuple(self.links), tuple(self.placements),
                           used, self.budget - used, self.status, self.chain)

    def place(self, word: str) -> PlacementResult:
        if self.status != "in_progress":
            raise GameOver(f"game is {self.status}")
        word = word.strip().lower()
        if not WORD_RE.match(word):
            answer = _Submitted(refused="invalid")
        elif word in self.board:
            answer = _Submitted(refused="duplicate")
        else:
            answer = self._submit(word)
        placement, added, evicted = self._record(word, answer)
        if answer.status and answer.status != _SERVER_STATUS[self.status]:
            raise RulesMismatch(f"after {word!r} the game says {answer.status!r}, our Board says {self.status!r}")
        return PlacementResult(placement, tuple(added), tuple(evicted), self.observation())

    def _record(self, word: str, answer: _Submitted) -> tuple[Placement, list[Link], list[Link]]:
        """Put one answered Placement on the Board; returns it with the Links it added and evicted."""
        added: list[Link] = []
        evicted: list[Link] = []
        n = len(self.placements) + 1
        if answer.refused:
            placement = Placement(n, word, "refused", answer.refused)
        else:
            new = [Link(word, w, s) for w, s in answer.scores]
            self.links, evicted = prune_links(self.links, new)
            added = [x for x in new if x in self.links]
            self.board.append(word)
            placement = Placement(n, word, "linked" if added else "unlinked", None, answer.scores)
        self.placements.append(placement)
        self.chain = find_chain(self.links, self.tl, self.br)
        if self.chain:
            self.status = "won"
        elif len(self.board) >= BOARD_CAP:
            self.status = "game-cap-lost"  # the game's own end comes first
        elif len(self.placements) >= self.budget:
            self.status = "budget-lost"
        return placement, added, evicted


class FakeEnvironment(_BoardEnvironment):
    """Plays offline: Pair Scores come from a table (missing pairs score 0)."""

    def __init__(self, tl: str, br: str, scores: Mapping[tuple[str, str], float], *,
                 budget: int = 48, dictionary: set[str] | None = None) -> None:
        super().__init__(budget)
        self.pair = (tl, br)
        self.scores = {frozenset(k): v for k, v in scores.items()}
        self.dictionary = dictionary

    def _begin(self, game: Game) -> tuple[str, str]:
        return self.pair

    def _submit(self, word: str) -> _Submitted:
        if self.dictionary is not None and word not in self.dictionary:
            return _Submitted(refused="invalid")
        return _Submitted(tuple((w, self.scores.get(frozenset((word, w)), 0.0)) for w in self.board))

    def resume(self, game: Game, history: Sequence[Placement]) -> tuple[Observation, tuple[PlacementResult, ...]]:
        """Replay `history` on a fresh Board (the Fake keeps nothing between runs)."""
        self.start(game)
        for p in history:
            self._record(p.word, _Submitted(p.scores, refused=p.reason))
        return self.observation(), ()


class LinxiconEnvironment(_BoardEnvironment):
    """Plays linxicon.com through one client (one cookie, one Player identity).

    The game's status after each Placement must agree with the local Board,
    or `RulesMismatch` is raised: the server is the authority on the rules.
    """

    def __init__(self, client: LinxiconClient, *, budget: int = 48) -> None:
        super().__init__(budget)
        self.client = client

    def _begin(self, game: Game) -> tuple[str, str]:
        if game.type == "daily":
            state = self.client.load("daily")
            if not _fresh(state):
                raise LinxiconError("this cookie has already started today's Daily; resume it from its Trace")
        elif game.pair:
            # Same-cookie retry of the cookie's latest round; a round not yet played is used as is.
            state = self.client.load("practice")
            if not _fresh(state) and (state.tl, state.br) == game.pair:
                state = self.client.retry_practice(state.session.round_id)
            if (state.tl, state.br) != game.pair:
                raise LinxiconError(f"this cookie holds {state.tl}/{state.br}, not {'/'.join(game.pair)}")
        else:
            state = self.client.load("practice")
            if not _fresh(state):
                state = self.client.new_practice(state.session.round_id)
        if not _fresh(state):
            raise LinxiconError(f"expected a fresh round, got {state.session}")
        self._use(state)
        return state.tl, state.br

    def _use(self, state: GameState) -> None:
        self.state = state
        self.revision = state.session.revision

    def resume(self, game: Game, history: Sequence[Placement]) -> tuple[Observation, tuple[PlacementResult, ...]]:
        """Pick up the Game this cookie left in progress (after a crash).

        `history` is the Placements so far, from the Trace; it is replayed
        locally and checked against the game's page. Words the page has past
        the end of `history` (the game took them, the Trace never heard) are
        recovered with the Links drawn for them, and returned as PlacementResults
        for the Trace.
        """
        state = self.client.load(game.type)
        if state.session.status != "in_progress":
            raise LinxiconError(f"cannot resume: the game is {state.session.status}")
        self._use(state)
        self._reset(state.tl, state.br)
        for p in history:
            placement, _, _ = self._record(p.word, _Submitted(p.scores, refused=p.reason))
            if placement.outcome != p.outcome:
                raise RulesMismatch(f"replaying {p.word!r}: the Trace says {p.outcome}, our Board says {placement.outcome}")
        page = list(state.words)
        if page[:len(self.board)] != self.board:
            raise LinxiconError(f"the Trace's Board {self.board} is not the game's {page}")
        recovered = []
        for word in page[len(self.board):]:
            scores = tuple((c.b if c.a == word else c.a, c.score) for c in state.connections
                           if word in (c.a, c.b) and {c.a, c.b} - {word} <= set(self.board))
            placement, added, evicted = self._record(word, _Submitted(scores))
            recovered.append(PlacementResult(placement, tuple(added), tuple(evicted), self.observation()))

        def drawn(links: Iterable[Link | Connection]) -> set[tuple[frozenset[str], float]]:
            return {(frozenset((x.a, x.b)), round(x.score, 9)) for x in links}

        if drawn(self.links) != drawn(state.connections):
            raise LinxiconError("the Links rebuilt from the Trace are not the ones the game draws")
        if self.status != "in_progress":
            raise RulesMismatch(f"the game is in progress, our Board says {self.status!r}")
        return self.observation(), tuple(recovered)

    def _submit(self, word: str) -> _Submitted:
        s = self.state.session
        if self.state.game_type == "practice":
            r = self.client.submit_practice(play_id=s.play_id, round_id=s.round_id or "", word=word,
                                            base_revision=self.revision)
        else:
            r = self.client.submit_daily(play_id=s.play_id, game_number=self.state.game_id, word=word,
                                         base_revision=self.revision)
        if r.kind in ("updated", "replayed"):
            self.revision = r.revision if r.revision is not None else self.revision
            return _Submitted(r.scores, status=r.status)
        if r.kind == "rejected" and r.reason in _REFUSED:
            return _Submitted(refused=_REFUSED[r.reason])
        raise LinxiconError(f"submit {word!r}: {r}")


_REFUSED: dict[str, RefusedReason] = {"invalid_word": "invalid", "duplicate_word": "duplicate"}


def _fresh(state: GameState) -> bool:
    return state.session.status == "in_progress" and list(state.words) == [state.tl, state.br]
