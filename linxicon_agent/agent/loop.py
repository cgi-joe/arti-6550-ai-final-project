"""Baseline turn loop, independent of the live adapter and the CLI runner."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from linxicon_agent.agent.openrouter import OpenRouterClient, OpenRouterError
from linxicon_agent.agent.prompts import board_state, messages, output_schema, ranked_anchors
from linxicon_agent.env.environment import Environment, Game, Observation, Placement
from linxicon_agent.env.rules import WORD_RE
from linxicon_agent.trace.trace import TraceWriter


class CandidateExhausted(RuntimeError):
    """A turn needs an incident/resume; no legal Candidate was generated."""


def _parse(content: str, generator: str) -> dict[str, Any]:
    output = json.loads(content)
    keys = {"candidates", "pick"} if generator == "b" else {"candidates"}
    if not isinstance(output, dict) or set(output) != keys:
        raise ValueError("Expected an object with " + ", ".join(sorted(keys)))
    candidates = output["candidates"]
    count = 1 if generator == "a" else 10
    if not isinstance(candidates, list) or len(candidates) != count:
        raise ValueError(f"Expected exactly {count} Candidates")
    for candidate in candidates:
        if (not isinstance(candidate, dict) or set(candidate) != {"word", "intended_links"}
                or not isinstance(candidate["word"], str)
                or not isinstance(candidate["intended_links"], list)
                or any(not isinstance(w, str) for w in candidate["intended_links"])):
            raise ValueError("Each Candidate needs a word and an intended_links array of words")
    if generator == "b" and not isinstance(output["pick"], str):
        raise ValueError("pick must be a Candidate word")
    return output


class Agent:
    def __init__(self, client: OpenRouterClient, *, generator: str,
                 is_invalid: Callable[[str], bool] | None = None) -> None:
        if generator not in ("a", "b"):
            raise ValueError("S4 supports generators a and b")
        self.client, self.generator = client, generator
        self.is_invalid = is_invalid
        self.reset()

    def reset(self) -> None:
        self._anchor: tuple[str, str] | None = None
        self._stagnant = 0
        self._last_placement = 0

    def choose(self, obs: Observation, trace: TraceWriter) -> str:
        state = board_state(obs)
        pairs = ranked_anchors(obs, state)
        identities = [(p["start"], p["target"]) for p in pairs]
        if obs.placements_used == 0:
            self.reset()
        new = obs.placements[self._last_placement:]
        if self._anchor not in identities or any(p.outcome == "linked" for p in new):
            index, self._stagnant = 0, 0
        else:
            self._stagnant += len(new)
            index = identities.index(self._anchor)
            if self._stagnant >= 2:
                index = (index + 1) % len(pairs)
                self._stagnant = 0
        anchor = pairs[index]
        self._anchor = identities[index]
        self._last_placement = obs.placements_used
        state["anchor"] = anchor
        prompt = messages(state, self.generator)
        candidates = []
        calls = []
        attempts = []
        selected = None
        requested_pick = None
        selection_reason = None
        error = None
        usage_complete = True
        batch = 0
        try:
            for batch in range(2):
                try:
                    completion = self.client.complete(prompt, output_schema(self.generator))
                except OpenRouterError as exc:
                    if exc.usage is not None:
                        calls.append(exc.usage)
                    else:
                        usage_complete = False
                    raise
                calls.append(completion.usage)
                attempt = {"batch": batch, "error": None, "output": completion.content}
                attempts.append(attempt)
                try:
                    if completion.finish_reason != "stop":
                        raise ValueError(f"Incomplete output: {completion.finish_reason}")
                    output = _parse(completion.content, self.generator)
                except (ValueError, TypeError) as exc:
                    attempt["error"] = str(exc)
                    prompt = messages(state, self.generator) + [{
                        "role": "user", "content": "Your output was unusable: " + str(exc)
                        + ". Return the requested JSON with different Candidates.",
                    }]
                    continue
                seen: set[str] = set()
                refused = {p.word for p in obs.placements if p.outcome == "refused"}
                current = []
                for raw in output["candidates"]:
                    word = raw["word"].strip().lower()
                    reason = None
                    if not WORD_RE.fullmatch(word):
                        reason = "format"
                    elif word in obs.board:
                        reason = "on_board"
                    elif word in refused:
                        reason = "refused"
                    elif self.is_invalid and self.is_invalid(word):
                        reason = "kb_invalid"
                    elif word in seen:
                        reason = "duplicate"
                    seen.add(word)
                    current.append({**raw, "raw_word": raw["word"], "word": word,
                                    "filter_reason": reason, "batch": batch})
                candidates.extend(current)
                survivors = [c["word"] for c in current if c["filter_reason"] is None]
                if survivors:
                    pick = output.get("pick", "").strip().lower()
                    requested_pick = pick if self.generator == "b" else None
                    selected = pick if pick in survivors else survivors[0]
                    selection_reason = ("single" if self.generator == "a" else
                                        "pick" if pick in survivors else "pick_filtered")
                    return selected
                prompt = messages(state, self.generator) + [{
                    "role": "user", "content": "No Candidate survived. Propose different words. "
                    + json.dumps(current),
                }]
            raise CandidateExhausted("No Candidate survived the two allowed batches")
        except Exception as exc:
            error = str(exc)
            raise
        finally:
            usage = {key: sum(call[key] for call in calls) for key in
                     ("prompt_tokens", "completion_tokens", "cost_usd", "latency_ms")}
            trace.turn(generator=self.generator, n=obs.placements_used + 1, anchor=anchor,
                       candidates=candidates, selected=selected, error=error,
                       requested_pick=requested_pick, selection_reason=selection_reason,
                       kb_hint=None,
                       attempts=attempts,
                       regenerated=batch == 1,
                       llm={**usage, "calls": calls, "usage_complete": usage_complete,
                            "temperature": "model default"})


def play_game(env: Environment, game: Game, agent: Agent, trace: TraceWriter, *,
              history: Sequence[Placement] | None = None) -> Observation:
    """Play `game` to its end. With `history` (the Trace's Placements so far),
    the game is resumed rather than started."""
    agent.reset()
    obs = None
    try:
        if history is None:
            obs = env.start(game)
            trace.game_start(obs)
        else:
            obs, recovered = env.resume(game, history)
            trace.incident("resumed", placements=len(history))
            for r in recovered:
                trace.incident("recovered", word=r.placement.word, n=r.placement.n,
                               note="on the game's page but not in the Trace; scores are its drawn Links only")
                trace.placement(r)
        while obs.status == "in_progress":
            result = env.place(agent.choose(obs, trace))
            trace.placement(result)
            obs = result.observation
    except Exception as exc:
        trace.incident(str(exc), error_type=type(exc).__name__,
                       placements_used=obs.placements_used if obs is not None else None)
        raise
    trace.game_end(obs)
    return obs
