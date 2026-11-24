"""Baseline turn loop, independent of the live adapter and the CLI runner."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from typing import Any

from linxicon_agent.agent.openrouter import OpenRouterClient, OpenRouterError
from linxicon_agent.agent.prompts import NUDGES, board_state, messages, output_schema, ranked_anchors
from linxicon_agent.agent.value import LAMBDA, TAU, side_p, value
from linxicon_agent.env.environment import Environment, Game, Observation, Placement
from linxicon_agent.env.rules import LINK_THRESHOLD, WORD_RE
from linxicon_agent.jev.calibration import CalibrationMap
from linxicon_agent.jev.client import JevClient, JevError
from linxicon_agent.kb.lessons import Lesson, render
from linxicon_agent.kb.store import KnowledgeBase
from linxicon_agent.local.planner import Planner
from linxicon_agent.local.scorer import LocalScorer
from linxicon_agent.trace.trace import TraceWriter


# What a shortlist Player's prompt says about its suggestions.
SUGGESTIONS_ABOUT = ("Words a word-similarity tool expects to Link to the Start Side and Target Side, best first. "
                     "Use any of them, or propose your own.")

# Batches a turn may request while no Candidate survives (spec §5: never quit early).
MAX_BATCHES = 10


class CandidateExhausted(RuntimeError):
    """A turn needs an incident/resume; no legal Candidate was generated."""


def _retry(state: dict[str, Any], generator: str, problem: str, listed: list[dict[str, Any]],
           lessons: str = "") -> list[dict[str, str]]:
    """The regeneration prompt. `listed` is every Candidate filtered so far this turn,
    not just the last batch's, so the model can't cycle back to one it already tried."""
    note = problem + " Propose different words, none of them in dont_repeat."
    if listed:
        note += " Candidates filtered or scored this turn: " + json.dumps(listed)
    return messages(state, generator, lessons) + [{"role": "user", "content": note}]


def _parse(content: str, generator: str) -> dict[str, Any]:
    output = json.loads(content)
    keys = {"candidates", "pick"} if generator == "b" else {"candidates"}
    if not isinstance(output, dict) or set(output) != keys:
        raise ValueError("Expected an object with " + ", ".join(sorted(keys)))
    candidates = output["candidates"]
    count = 1 if generator == "a" else 10
    if not isinstance(candidates, list) or len(candidates) != count:
        raise ValueError(f"Expected exactly {count} Candidates")
    fields = {"word", "intended_links"} | ({"p_start", "p_target"} if generator == "c" else set())
    for candidate in candidates:
        if (not isinstance(candidate, dict) or set(candidate) != fields
                or not isinstance(candidate["word"], str)
                or not isinstance(candidate["intended_links"], list)
                or any(not isinstance(w, str) for w in candidate["intended_links"])):
            raise ValueError("Each Candidate needs " + ", ".join(sorted(fields)))
        if generator == "c" and any(type(candidate[k]) not in (int, float) or not 0 <= candidate[k] <= 1
                                    for k in ("p_start", "p_target")):
            raise ValueError("p_start and p_target must be probabilities from 0 to 1")
    if generator == "b" and not isinstance(output["pick"], str):
        raise ValueError("pick must be a Candidate word")
    return output


class Agent:
    def __init__(self, client: OpenRouterClient, *, generator: str,
                 kb: KnowledgeBase | None = None, is_invalid: Callable[[str], bool] | None = None,
                 jev: JevClient | None = None, calibration: CalibrationMap | None = None,
                 lam: float = LAMBDA, tau: float = TAU, nudge: str | None = None,
                 lessons: tuple[Lesson, ...] | None = None, local: LocalScorer | None = None,
                 shortlist: int | None = None) -> None:
        if generator not in ("a", "b", "c", "J", "N", "P"):
            raise ValueError(f"Unknown generator {generator!r}")
        if nudge is not None and nudge not in NUDGES:
            raise ValueError(f"Unknown nudge {nudge!r}")
        if generator == "J" and (jev is None or calibration is None):
            raise ValueError("Generator J needs a Jev client and a calibration map")
        if generator == "J" and calibration.model != jev.model:
            raise ValueError(f"Calibration map is for {calibration.model}, not {jev.model}")
        if generator in ("N", "P") and local is None:
            raise ValueError(f"Generator {generator} needs a local scorer")
        if shortlist is not None and generator != "N":
            raise ValueError("shortlist is for generator N")
        self.client, self.generator = client, generator
        self.kb = kb or KnowledgeBase.off()
        self.is_invalid = is_invalid or (self.kb.is_invalid if self.kb.enabled else None)
        self.jev, self.calibration, self.lam, self.tau = jev, calibration, lam, tau
        self.nudge = nudge
        self.lessons = lessons  # None: no Lessons (the Roster); a run-trial --lessons run sets them between Games
        self.local = local  # (N) and (P): the local Pair Score (docs/local-scorer.md)
        self.shortlist = shortlist  # (N): suggest this many local-scorer words in the prompt (docs/local-scorer.md)
        self.planner = Planner(local) if generator == "P" or shortlist else None
        self.reset()

    def reset(self) -> None:
        self._anchor: tuple[str, str] | None = None
        self._stagnant = 0
        self._last_placement = 0
        self._jev_cache: dict[tuple[str, str], float] = {}

    def _jev_p(self, words: list[str], board_words: list[str], calls: list[dict[str, Any]]) -> None:
        """Fill the Game's cache with raw p for every (Board word, Candidate) pair the KB has no Pair Score
        for, one request per Board word."""
        todo = {w: [c for c in words if (w, c) not in self._jev_cache and self.kb.pair_score(w, c) is None]
                for w in board_words}
        todo = {w: cs for w, cs in todo.items() if cs}

        def one(board_word: str) -> tuple[str, list[str], dict[str, float] | None, Exception | None]:
            try:
                p, usage = self.jev.link_p(board_word, todo[board_word])
                calls.append(usage)
                return board_word, todo[board_word], p, None
            except JevError as exc:
                if exc.usage is not None:
                    calls.append(exc.usage)
                else:
                    self._jev_usage_complete = False
                return board_word, todo[board_word], None, exc

        with ThreadPoolExecutor(max_workers=max(len(todo), 1)) as pool:
            results = list(pool.map(one, todo))
        for board_word, _, p, exc in results:
            if exc is not None:
                raise exc
            for c, v in p.items():
                self._jev_cache[(board_word, c)] = v

    def _score(self, current: list[dict[str, Any]], state: dict[str, Any], calls: list[dict[str, Any]]) -> None:
        """Add P_S, P_T, m_S, m_T and V to each surviving Candidate; for (J) also p_raw and p, for (N)
        local_score and p. (c) reports P_S and P_T itself and uses m ≈ P."""
        survivors = [c for c in current if c["filter_reason"] is None]
        if self.generator == "c":
            for c in survivors:
                c["P_S"] = c["m_S"] = c["p_start"]
                c["P_T"] = c["m_T"] = c["p_target"]
                c["V"] = value(c["P_S"], c["P_T"], c["m_S"], c["m_T"], self.lam)
            return
        sides = state["start_side"] + state["target_side"]
        if self.generator == "J":
            started = perf_counter()
            try:
                self._jev_p([c["word"] for c in survivors], sides, calls)
            finally:
                self._jev_wait_ms += (perf_counter() - started) * 1000
        for c in survivors:
            # A known KB Pair Score replaces the scorer's p: 1 if it clears the Link threshold, else 0.
            c["p_kb"] = {w: s for w in sides if (s := self.kb.pair_score(w, c["word"])) is not None}
            if self.generator == "J":
                c["p_raw"] = {w: self._jev_cache[(w, c["word"])] for w in sides if w not in c["p_kb"]}
                forecast = {w: self.calibration(p) for w, p in c["p_raw"].items()}
            else:
                c["local_score"] = {w: round(self.local.score(w, c["word"]), 6) for w in sides if w not in c["p_kb"]}
                forecast = {w: self.local.p_of(s) for w, s in c["local_score"].items()}
            c["p"] = {w: float(c["p_kb"][w] >= LINK_THRESHOLD) if w in c["p_kb"] else forecast[w] for w in sides}
            c["P_S"], c["m_S"] = side_p(c["p"], state["start_side"])
            c["P_T"], c["m_T"] = side_p(c["p"], state["target_side"])
            c["V"] = value(c["P_S"], c["P_T"], c["m_S"], c["m_T"], self.lam)

    def _plan(self, obs: Observation, trace: TraceWriter) -> str:
        """(P): place the first new word of the shortest local Chain from the Start Side to the Target Side.
        No model call; a turn with no Chain at any relaxation stops the Game (`CandidateExhausted`)."""
        state = board_state(obs)
        started = perf_counter()
        found = self.planner.plan(state["start_side"], state["target_side"],
                                  [*obs.board, *(p.word for p in obs.placements)])
        error = None if found else "No local Chain at any relaxation"
        chain, min_p, min_zipf = found or ([], None, None)
        selected = chain[1] if found else None
        trace.turn(generator="P", n=obs.placements_used + 1,
                   anchor={"start": chain[0], "target": chain[-1], "score": None} if found else None,
                   candidates=[{"word": selected, "filter_reason": None, "batch": 0,
                                "intended_links": [chain[0]]}] if found else [],
                   selected=selected, error=error, selection_reason="plan" if found else None,
                   plan={"chain": chain, "min_p": min_p, "min_zipf": min_zipf,
                         "ms": round((perf_counter() - started) * 1000)},
                   attempts=[], regenerated=False,
                   llm={"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0, "latency_ms": 0,
                        "calls": [], "usage_complete": True, "temperature": None},
                   local={"map_sha256": self.local.map.sha256})
        if not found:
            raise CandidateExhausted(error)
        return selected

    def choose(self, obs: Observation, trace: TraceWriter) -> str:
        if self.generator == "P":
            if obs.placements_used == 0:
                self.reset()
            return self._plan(obs, trace)
        state = board_state(obs)
        pairs = ranked_anchors(obs, state)
        identities = [(p["start"], p["target"]) for p in pairs]
        if obs.placements_used == 0:
            self.reset()
        new = obs.placements[self._last_placement:]
        stuck = False  # a Stuck turn: 2 Placements without a new Link, so move on to the next Anchor Pair
        if self._anchor not in identities or any(p.outcome == "linked" for p in new):
            index, self._stagnant = 0, 0
        else:
            self._stagnant += len(new)
            index = identities.index(self._anchor)
            if self._stagnant >= 2:
                index = (index + 1) % len(pairs)
                self._stagnant, stuck = 0, True
        anchor = pairs[index]
        self._anchor = identities[index]
        self._last_placement = obs.placements_used
        state["anchor"] = anchor
        hints = self.kb.hints(obs) if self.kb.enabled else None
        if hints is not None:
            state["knowledge_base"] = hints.prompt()
        suggestions = None
        if self.shortlist:
            suggestions = self.planner.suggest(state["start_side"], state["target_side"],
                                               [*obs.board, *(p.word for p in obs.placements)], self.shortlist)
            state["suggestions"] = {"about": SUGGESTIONS_ABOUT, "words": suggestions}
        nudged = self.nudge is not None and stuck
        if nudged:
            state["tip"] = NUDGES[self.nudge]
        lessons = render(self.lessons or ())
        prompt = messages(state, self.generator, lessons)
        candidates = []
        calls = []
        jev_calls: list[dict[str, Any]] = []
        self._jev_usage_complete = True
        self._jev_wait_ms = 0.0
        attempts = []
        selected = None
        requested_pick = None
        selection_reason = None
        error = None
        usage_complete = True
        batch = 0
        first_scored = None  # (c)/(J): the batch whose survivors were scored first
        rejected: list[dict[str, Any]] = []  # filtered Candidates, one per word, across this turn's batches
        try:
            for batch in range(MAX_BATCHES):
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
                    if first_scored is not None:
                        break
                    prompt = _retry(state, self.generator, f"Your output was unusable: {exc}.", rejected, lessons)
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
                rejected += [{"word": c["word"], "filter_reason": c["filter_reason"]} for c in current
                             if c["filter_reason"] not in (None, "duplicate")
                             and all(r["word"] != c["word"] for r in rejected)]
                survivors = [c["word"] for c in current if c["filter_reason"] is None]
                if self.generator in ("c", "J", "N"):
                    if survivors:
                        self._score(current, state, jev_calls)
                        best = max((c for c in current if c["filter_reason"] is None), key=lambda c: c["V"])
                        if best["V"] >= self.tau:
                            selected, selection_reason = best["word"], "best_value"
                            return selected
                        if first_scored is None:
                            first_scored = batch
                    # Below τ regenerates once; batches with no survivor don't count toward that.
                    if first_scored is not None and batch > first_scored:
                        break
                    prompt = _retry(state, self.generator,
                                    "No Candidate reached the value threshold." if survivors
                                    else "No Candidate survived.",
                                    [{"word": c["word"], "V": c["V"]} for c in current
                                     if c["filter_reason"] is None] + rejected, lessons)
                    continue
                if survivors:
                    pick = output.get("pick", "").strip().lower()
                    requested_pick = pick if self.generator == "b" else None
                    selected = pick if pick in survivors else survivors[0]
                    selection_reason = ("single" if self.generator == "a" else
                                        "pick" if pick in survivors else "pick_filtered")
                    return selected
                prompt = _retry(state, self.generator, "No Candidate survived.", rejected, lessons)
            # (c), (J) and (N) never quit early: an unusable or weak regeneration still leaves the scored batch.
            scored = [c for c in candidates if "V" in c]
            if scored:
                selected = max(scored, key=lambda c: c["V"])["word"]
                selection_reason = "best_of_both"
                return selected
            raise CandidateExhausted(f"No Candidate survived the {MAX_BATCHES} allowed batches")
        except Exception as exc:
            error = str(exc)
            raise
        finally:
            usage = {key: sum(call[key] for call in calls) for key in
                     ("prompt_tokens", "completion_tokens", "cost_usd", "latency_ms")}
            trace.turn(generator=self.generator, n=obs.placements_used + 1, anchor=anchor,
                       candidates=candidates, selected=selected, error=error,
                       requested_pick=requested_pick, selection_reason=selection_reason,
                       kb_hints=hints.prompt() if hints is not None else None,
                       kb_hint=hints.kind_of(selected) if hints is not None and selected else None,
                       **({"nudge": nudged} if self.nudge is not None else {}),  # Roster Traces stay unchanged
                       **({"lessons": [x.id for x in self.lessons]} if self.lessons is not None else {}),
                       **({"suggestions": suggestions} if suggestions is not None else {}),
                       attempts=attempts,
                       regenerated=batch >= 1,
                       llm={**usage, "calls": calls, "usage_complete": usage_complete,
                            "temperature": "model default"},
                       **({"jev": {"input_tokens": sum(c["input_tokens"] for c in jev_calls),
                                   "cost_usd": sum(c["cost_usd"] for c in jev_calls),
                                   "latency_ms": self._jev_wait_ms,
                                   "calls": jev_calls, "usage_complete": self._jev_usage_complete,
                                   "calibration_sha256": self.calibration.sha256}}
                          if self.generator == "J" else {}),
                       **({"local": {"map_sha256": self.local.map.sha256}} if self.generator == "N" else {}))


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
