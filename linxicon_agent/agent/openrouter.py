"""Small, synchronous OpenRouter Chat Completions client; no paid retries.

See https://openrouter.ai/docs/api/reference/overview and
https://openrouter.ai/docs/guides/features/structured-outputs.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from dataclasses import dataclass
from time import perf_counter
from typing import Any

import httpx


@dataclass(frozen=True)
class Completion:
    content: str
    usage: dict[str, Any]
    finish_reason: str


class OpenRouterError(RuntimeError):
    def __init__(self, message: str, *, usage: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.usage = usage


class OpenRouterClient:
    def __init__(self, *, api_key: str | None = None,
                 model: str = "anthropic/claude-haiku-5.5",
                 reasoning_effort: str | None = None,
                 transport: httpx.BaseTransport | None = None,
                 before_call: Callable[[], None] | None = None,
                 on_usage: Callable[[dict[str, Any]], None] | None = None) -> None:
        key = api_key if api_key is not None else os.environ.get("OPENROUTER_API_KEY")
        if not key:
            raise ValueError("OPENROUTER_API_KEY is required")
        self.model, self.reasoning_effort = model, reasoning_effort
        self.before_call, self.on_usage = before_call, on_usage
        self.http = httpx.Client(base_url="https://openrouter.ai/api/v1/", timeout=60,
                                 headers={"Authorization": f"Bearer {key}"}, transport=transport)

    def __enter__(self) -> OpenRouterClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self.http.close()

    def complete(self, messages: list[dict[str, str]], schema: dict[str, Any], *,
                 name: str = "candidates") -> Completion:
        """Sampling is the model's default: no Haiku 5.5 endpoint accepts `temperature`.
        Reasoning is off unless the client names an effort: Sonnet 5.5's endpoints refuse to turn it off."""
        if self.before_call:
            self.before_call()
        started = perf_counter()
        payload = {
            "model": self.model, "messages": messages,
            "max_tokens": 2048,
            "reasoning": {"effort": self.reasoning_effort} if self.reasoning_effort else {"enabled": False},
            "provider": {"require_parameters": True},
            "response_format": {"type": "json_schema", "json_schema": {
                "name": name, "strict": True, "schema": schema,
            }},
        }
        try:
            response = self.http.post("chat/completions", json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise OpenRouterError(f"OpenRouter request failed: {exc}; reconcile billing before resume") from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise OpenRouterError("OpenRouter returned invalid JSON; reconcile billing before resume") from exc
        if not isinstance(data, dict):
            raise OpenRouterError("OpenRouter returned an invalid response object")
        if "error" in data and "usage" not in data:
            raise OpenRouterError(f"OpenRouter error: {data['error']}")
        try:
            billing = data["usage"]
            cost = billing["cost"]
            if type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0:
                raise ValueError("invalid cost")
            if any(type(billing[k]) is not int or billing[k] < 0
                   for k in ("prompt_tokens", "completion_tokens")):
                raise ValueError("invalid token counts")
        except (KeyError, TypeError, ValueError) as exc:
            raise OpenRouterError(f"Missing or invalid OpenRouter usage for {data.get('id')}; "
                                  "reconcile billing before resume") from exc
        usage = {"prompt_tokens": billing["prompt_tokens"],
                 "completion_tokens": billing["completion_tokens"],
                 "cost_usd": cost,
                 "latency_ms": (perf_counter() - started) * 1000,
                 "request_id": data.get("id"), "model": data.get("model")}
        if self.reasoning_effort:
            usage["reasoning_tokens"] = (billing.get("completion_tokens_details") or {}).get("reasoning_tokens")
        if self.on_usage:
            try:
                self.on_usage(usage)
            except Exception as exc:
                raise OpenRouterError("OpenRouter usage callback failed", usage=usage) from exc
        if "error" in data:
            raise OpenRouterError(f"OpenRouter error: {data['error']}", usage=usage)
        try:
            choice = data["choices"][0]
            return Completion(choice["message"]["content"], usage, choice["finish_reason"])
        except (KeyError, IndexError, TypeError) as exc:
            raise OpenRouterError("OpenRouter returned no usable choice", usage=usage) from exc
