"""HTTP client for linxicon.com.

One client is one anonymous Player identity: its `player` cookie lives in a
jar persisted to disk, so a session can be resumed after a crash. Calls are
spaced at least `min_gap` seconds apart, and transient failures are retried
with the same request body, so a Placement retry reuses its `idempotencyKey`
and the server answers `replayed` instead of placing the word twice.

This module exposes the site's surface as-is; the Environment (S2) decides
what a Player may see. `update-semantics` lives in `oracle.py` and is for
offline use only.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import httpx

from linxicon_agent.adapter import discovery
from linxicon_agent.adapter.seroval import JSError, decode_response, encode_args, extract_page_state

BASE_URL = "https://linxicon.com"
ORIGIN = "https://linxicon.com"
Mode = Literal["daily", "practice"]


class LinxiconError(Exception):
    """The site answered in a way the adapter does not expect."""


class ServerFunctionError(LinxiconError):
    """A server function threw; `message` is the server's error message."""

    def __init__(self, function: str, message: str) -> None:
        super().__init__(f"{function}: {message}")
        self.function = function
        self.message = message


@dataclass(frozen=True)
class Session:
    play_id: str
    round_id: str | None  # Practice only
    revision: int
    status: str  # in_progress | won | lost


@dataclass(frozen=True)
class Connection:
    a: str
    b: str
    score: float


@dataclass(frozen=True)
class GameState:
    """A game as server-rendered into `/play/daily` or `/play/practice`."""

    game_id: int  # Daily number; 0 for Practice
    game_type: str  # "game" (Daily) | "practice"
    tl: str  # start word
    br: str  # target word
    similarity: float
    words: tuple[str, ...]  # Board words, starters first, in placement order
    connections: tuple[Connection, ...]  # drawn Links
    session: Session
    raw: dict[str, Any] = field(repr=False, compare=False)

    @classmethod
    def from_page(cls, state: dict[str, Any]) -> GameState:
        try:
            s = state.get("dailySession") or state.get("practiceSession")
            if s is None:
                raise LinxiconError("page has no dailySession or practiceSession")
            return cls(
                game_id=state["gameId"],
                game_type=state["gameType"],
                tl=state["starters"]["tl"],
                br=state["starters"]["br"],
                similarity=state["starters"]["similarity"],
                words=tuple(w["label"] for w in state["words"]),
                connections=tuple(
                    Connection(_node(c["from"]), _node(c["to"]), c["score"])
                    for c in state["connections"]
                ),
                session=Session(s["playId"], s.get("roundId"), s["revision"], s["status"]),
                raw=state,
            )
        except (KeyError, TypeError) as e:
            raise LinxiconError(f"unexpected page state shape: {e!r}") from e


def _node(node_id: str) -> str:
    if not node_id.startswith("node-"):
        raise LinxiconError(f"unexpected node id {node_id!r}")
    return node_id.removeprefix("node-")


@dataclass(frozen=True)
class SubmitResult:
    """The server's answer to a Placement.

    `kind`: `updated` (placed), `replayed` (same idempotencyKey seen before;
    carries the original answer), `rejected` (see `reason`: `invalid_word`,
    `duplicate_word`, `stale_round`, `play_not_found`), or `stale`
    (`base_revision` was behind `current_revision`).
    """

    kind: str
    revision: int | None = None
    status: str | None = None
    word: str | None = None
    scores: tuple[tuple[str, float], ...] = ()  # vs every Board word, sub-threshold included
    reason: str | None = None
    current_revision: int | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def from_response(cls, v: Any) -> SubmitResult:
        if not isinstance(v, dict) or "kind" not in v:
            raise LinxiconError(f"unexpected submit response: {v!r}")
        word = v.get("acceptedWord") or {}
        return cls(
            kind=v["kind"],
            revision=v.get("revision"),
            status=v.get("status"),
            word=word.get("word"),
            scores=tuple((c["word"], c["score"]) for c in word.get("connections") or ()),
            reason=v.get("reason"),
            current_revision=v.get("currentRevision"),
            raw=v,
        )


def jar_path(root: Path, player: str, game_type: str, game_id: int | str) -> Path:
    """Where the cookie jar for one (Player, gameType, gameId) lives."""
    return root / player / f"{game_type}-{game_id}.json"


class LinxiconClient:
    def __init__(
        self,
        jar: Path | None = None,
        *,
        functions: dict[str, str] | None = None,
        min_gap: float = 1.0,
        max_attempts: int = 5,
        backoff: float = 2.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        on_response: Callable[[str, httpx.Response], None] | None = None,
        throttle: Callable[[], None] | None = None,
    ) -> None:
        self.jar = jar
        self.min_gap = min_gap
        self.max_attempts = max_attempts
        self.backoff = backoff
        self._sleep = sleep
        self._clock = clock
        self._last: float | None = None
        self._on_response = on_response
        self._throttle = throttle  # a rate shared with other clients, on top of `min_gap`
        self._functions = functions
        self.http = httpx.Client(
            base_url=BASE_URL,
            headers={"Origin": ORIGIN},
            timeout=30,
            transport=transport,
        )
        if jar is not None and jar.exists():
            for c in json.loads(jar.read_text()):
                self.http.cookies.set(c["name"], c["value"], domain=c["domain"], path=c["path"])

    # --- plumbing ---------------------------------------------------------

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> LinxiconClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _wait_turn(self) -> None:
        if self._last is not None:
            gap = self.min_gap - (self._clock() - self._last)
            if gap > 0:
                self._sleep(gap)
        if self._throttle:
            self._throttle()
        self._last = self._clock()

    def _send(self, label: str, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Send with rate limiting and retries on network errors, 429 and 5xx."""
        for attempt in range(1, self.max_attempts + 1):
            self._wait_turn()
            try:
                r = self.http.request(method, url, **kwargs)
            except httpx.TransportError:
                if attempt == self.max_attempts:
                    raise
            else:
                self._save_jar()
                if self._on_response:
                    self._on_response(label, r)
                if r.status_code != 429 and r.status_code < 500:
                    return r
                if attempt == self.max_attempts:
                    raise LinxiconError(f"{label}: HTTP {r.status_code} after {attempt} attempts")
            self._sleep(self.backoff * 2 ** (attempt - 1))
        raise AssertionError("unreachable")

    def _save_jar(self) -> None:
        if self.jar is None:
            return
        cookies = [
            {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path}
            for c in self.http.cookies.jar
        ]
        self.jar.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.jar.with_suffix(".tmp")
        tmp.write_text(json.dumps(cookies, indent=1))
        os.replace(tmp, self.jar)

    @property
    def functions(self) -> dict[str, str]:
        """Server-function name → ID, discovered from the bundles on first use."""
        if self._functions is None:
            page = self._send("discover", "GET", "/play/practice")
            page.raise_for_status()

            def fetch(path: str) -> str:
                r = self._send("asset", "GET", path)
                r.raise_for_status()
                return r.text

            self._functions = discovery.discover(page.text, fetch)
        return self._functions

    def call(self, name: str, *args: Any) -> Any:
        """Call a server function and return its decoded value."""
        fn_id = self.functions[name]
        r = self._send(
            name,
            "POST",
            "/_server",
            params={"id": fn_id},
            content=encode_args(*args),
            headers={
                "X-Server-Id": fn_id,
                "X-Server-Instance": "server-fn:0",
                "Content-Type": "application/json",
            },
        )
        if r.status_code != 200:
            raise LinxiconError(f"{name}: HTTP {r.status_code}: {r.text[:200]}")
        value = decode_response(r.text)
        if isinstance(value, JSError):
            raise ServerFunctionError(name, value.message)
        if r.headers.get("x-error"):
            raise ServerFunctionError(name, r.headers["x-error"])
        return value

    # --- game surface -------------------------------------------------------

    def load(self, mode: Mode) -> GameState:
        """Load today's Daily or the current Practice round for this cookie."""
        r = self._send(f"load-{mode}", "GET", f"/play/{mode}")
        if r.status_code != 200:
            raise LinxiconError(f"load {mode}: HTTP {r.status_code}")
        return GameState.from_page(extract_page_state(r.text))

    def submit_practice(self, *, play_id: str, round_id: str, word: str, base_revision: int,
                        idempotency_key: str | None = None) -> SubmitResult:
        return SubmitResult.from_response(self.call("submit-linxicon-practice-word", {
            "playId": play_id,
            "word": word,
            "baseRevision": base_revision,
            "idempotencyKey": idempotency_key or str(uuid.uuid4()),
            "roundId": round_id,
        }))

    def submit_daily(self, *, play_id: str, game_number: int, word: str, base_revision: int,
                     idempotency_key: str | None = None,
                     recovery_attempt: bool = False) -> SubmitResult:
        return SubmitResult.from_response(self.call("submit-linxicon-daily-word", {
            "playId": play_id,
            "gameNumber": game_number,
            "word": word,
            "baseRevision": base_revision,
            "idempotencyKey": idempotency_key or str(uuid.uuid4()),
            "recoveryAttempt": recovery_attempt,
        }))

    def _practice_action(self, name: str, round_id: str | None) -> None:
        data = {"source": "practice"}
        if round_id:
            data["roundId"] = round_id
        r = self._send(name, "POST", "/_server", params={"id": self.functions[name]}, data=data)
        if r.status_code not in (302, 303) or not r.headers.get("location", "").endswith("/play/practice"):
            raise LinxiconError(f"{name}: expected redirect to /play/practice, got HTTP {r.status_code}")

    def retry_practice(self, round_id: str) -> GameState:
        """Replay the same Practice pair as a new round on this cookie."""
        self._practice_action("retry-linxicon-practice", round_id)
        return self.load("practice")

    def new_practice(self, round_id: str | None = None) -> GameState:
        """Start a fresh random Practice round on this cookie."""
        self._practice_action("new-linxicon-practice", round_id)
        return self.load("practice")
