"""Jev through OpenRouter's Decisions API: one batched `noul` request per Board word.

See https://docs.typesafe.ai/models.md and the question design in issue #7.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable, Sequence
from time import perf_counter
from typing import Any

import httpx

MODEL = "typesafe/jev-1.14-20261014"

# Questions by name. `strong` is the `turn_batched` question from prototype/jev-scoring (issue #7), the
# Roster's; `game` (trial-only) describes the game's own test (docs/jev-game-question.md): Numberbatch
# similarity or a WordNet relation, which counts sister terms, word forms and looser associations.
# `{i}` is the Candidate index.
QUESTIONS = {
    "strong": {
        "instructions": (
            "Is `candidates[{i}]` strongly related in meaning to `board_word`? Count any sense of either word. "
            "Strongly related means one of: synonyms or near-synonyms; one is a kind of the other (dog/animal); "
            "one is a part or member of the other (wheel/car); they belong to the same specific topic "
            "(violin/orchestra); or they are a strong, common association that most people would name "
            "(salt/pepper, rain/umbrella)."
        ),
        "criteria": {
            "true": "A clear, direct relation of one of those kinds exists for some sense of each word.",
            "false": "The words are unrelated, or only loosely or indirectly connected (needs an intermediate "
                     "idea, shares only a very broad domain, or merely can appear in the same sentence).",
        },
    },
    "game": {
        "instructions": (
            "Are `candidates[{i}]` and `board_word` related closely enough to link in a word-association game? "
            "Count any sense of either word, including rare ones. They link when, for some sense of each, they "
            "are synonyms or near-synonyms; one is a kind of the other (dog/animal); both are kinds of the same "
            "thing (dog/cat, violin/cello); one is a part, member or material of the other (wheel/car); one is a "
            "form of the other (decide/decision, quick/quickly) or its opposite (hot/cold); or they are clearly "
            "associated, as words that often share a context are (doctor/hospital, rain/umbrella, bread/butter)."
        ),
        "criteria": {
            "true": "At least one of those relations holds for some sense of each word, even an uncommon sense.",
            "false": "None of those relations holds: the words share only a very broad domain, or connecting them "
                     "needs an intermediate idea.",
        },
    },
}
QUESTION = "strong"


class JevError(RuntimeError):
    def __init__(self, message: str, *, usage: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.usage = usage


class JevClient:
    """Sends no sampling parameters: the Decisions API has none. No automatic retries."""

    def __init__(self, *, api_key: str | None = None, model: str = MODEL,
                 transport: httpx.BaseTransport | None = None, question: str = QUESTION,
                 before_call: Callable[[], None] | None = None,
                 on_usage: Callable[[dict[str, Any]], None] | None = None) -> None:
        key = api_key if api_key is not None else os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise ValueError("OPENROUTER_API_KEY is required")
        if question not in QUESTIONS:
            raise ValueError(f"Unknown Jev question {question!r}")
        self.model, self.question = model, question
        self.before_call, self.on_usage = before_call, on_usage
        self.http = httpx.Client(base_url="https://openrouter.ai/api/", timeout=60,
                                 headers={"Authorization": f"Bearer {key}"}, transport=transport)

    def __enter__(self) -> JevClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.http.close()

    def link_p(self, board_word: str, candidates: Sequence[str]) -> tuple[dict[str, float], dict[str, Any]]:
        """Raw p that each Candidate Links to `board_word`, and the call's billing."""
        if self.before_call:
            self.before_call()
        started = perf_counter()
        q = QUESTIONS[self.question]
        payload = {
            "model": self.model,
            "state": {"board_word": board_word, "candidates": list(candidates)},
            "questions": {f"c{i}": {"type": "noul", "criteria": q["criteria"],
                                    "instructions": q["instructions"].format(i=i)}
                          for i in range(len(candidates))},
        }
        try:
            response = self.http.post("alpha/decisions", json=payload)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise JevError(f"Jev request failed: {exc}; reconcile billing before resume") from exc
        try:
            billing = data["usage"]
            cost = billing["cost"]
            if type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0:
                raise ValueError("invalid cost")
            if type(billing["input_tokens"]) is not int or billing["input_tokens"] < 0:
                raise ValueError("invalid token count")
        except (KeyError, TypeError, ValueError) as exc:
            raise JevError(f"Missing or invalid Jev usage for {data.get('id') if isinstance(data, dict) else None}; "
                           "reconcile billing before resume") from exc
        usage = {"input_tokens": billing["input_tokens"], "cost_usd": cost,
                 "latency_ms": (perf_counter() - started) * 1000,
                 "request_id": data.get("id"), "model": data.get("model"), "board_word": board_word}
        if self.on_usage:
            try:
                self.on_usage(usage)
            except Exception as exc:
                raise JevError("Jev usage callback failed", usage=usage) from exc
        try:
            p = {c: data["answers"][f"c{i}"]["noul"] for i, c in enumerate(candidates)}
            if any(type(v) not in (int, float) or not 0 <= v <= 1 for v in p.values()):
                raise ValueError("noul outside [0, 1]")
        except (KeyError, TypeError, ValueError) as exc:
            raise JevError(f"Jev returned unusable answers: {exc}", usage=usage) from exc
        return p, usage
