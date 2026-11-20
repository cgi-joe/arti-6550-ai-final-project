# Baseline agent interface

The [Turn loop core: generators (a) and (b)](https://github.com/cgi-joe/linxicon_agent/issues/17)
implements spec §5 against the Environment and Trace interfaces. Generator
(a) proposes one Candidate. Generator (b) proposes ten and picks one.

## Runner integration

`Agent.choose(observation, trace)` returns a normalized word and writes one
`turn` event. The runner owns `Environment.place`, Placement events, incidents,
and Game boundaries when it calls `choose` directly. One Agent belongs to one
Player's Game; `reset()` clears its Anchor Pair state before another Game.
The next `choose` after a Placement uses the new Observation.

`play_game(environment, game, agent, trace)` owns the whole Game. It resets the
Agent, starts the Environment, writes the Game and Placement events, and returns
the final Observation. An exception writes an incident and propagates to the caller.
An incident does not write `game_end` or classify an unfinished Game as unsolved.

```python
from pathlib import Path

from linxicon_agent.agent.loop import Agent, play_game
from linxicon_agent.agent.openrouter import OpenRouterClient
from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.trace.trace import TraceWriter

game = Game("practice")
env = FakeEnvironment("twenty", "writing", {
    ("note", "twenty"): 0.6,
    ("note", "writing"): 0.2,
    ("write", "note"): 0.5,
    ("write", "writing"): 0.7,
})
# Uses OPENROUTER_API_KEY; this example makes paid model calls.
with OpenRouterClient() as client:
    with TraceWriter(Path("runs/trials/baseline/trace.jsonl"), player="baseline-a", game=game, trial=True) as trace:
        result = play_game(env, game, Agent(client, generator="a"), trace)
```

`OpenRouterClient` defaults to `anthropic/claude-haiku-5.5`; `model=` overrides
that identifier. Requests disable reasoning unless `reasoning_effort=` names an
effort (then each call's usage adds `reasoning_tokens`), require structured-output support,
and use a strict JSON schema. A Player's `model` and `reasoning_effort` settings set both. The client makes no automatic retries or model
substitutions. HTTP fixtures verify this request contract; a live model call and
CLI wiring remain integration checks.

The runner can supply two client callbacks:

- `before_call()`: runs before each HTTP request, including a regeneration.
  A raised exception prevents the request. This is the spend-guard and rate-limit hook.
- `on_usage(usage)`: runs after a response with valid billing, before Candidate
  parsing. The dictionary contains `request_id`, `model`, `prompt_tokens`,
  `completion_tokens`, `cost_usd`, and `latency_ms`.
  This is the ledger hook; it includes calls whose output is unusable.

If a paid response has no usable choice, `OpenRouterError.usage` retains its
billing. Missing or invalid billing stops the turn and marks
`llm.usage_complete=false`; the totals then cover only the known calls.
The incident requires billing reconciliation before resume.

## Candidate selection

The output envelope is `{"candidates": [{"word": "note", "intended_links": ["twenty"]}]}`.
Generator (b) adds a string `pick` containing a Candidate word.
The envelope contains exactly one Candidate for (a), or ten for (b).

Filtering follows the spec order: normalize, word format, on the Board,
Refused earlier in this Game, Knowledge Base invalidity, and batch duplicates.
`Agent(..., kb=knowledge_base)` supplies that check (`is_invalid=lookup` overrides it);
without a Knowledge Base, the check is off. There is no top-up of a partly filtered batch.

Generator (b) places its normalized `pick` if that word survives. If its pick
is filtered out or absent from the batch, it places the first surviving
Candidate and records `requested_pick` and `selection_reason="pick_filtered"`.
This fills an unspecified case without an extra model call.

An empty batch triggers a regeneration, repeated until a Candidate survives,
up to 10 batches per turn. Each retry prompt names every Candidate filtered so
far in the turn, not just the last batch's, and repeats that nothing in
`dont_repeat` may be proposed (the Pilot saw (a) alternate between two Refused
words when only the last batch was named). Sampling is
the model's default for every call, because no OpenRouter endpoint for Haiku 5.5
accepts `temperature`. Invalid JSON, a schema mismatch, or a truncated completion
counts as an empty batch. An API failure stops the turn immediately.
For (c) and (J), empty batches don't use up the one below-τ regeneration.
Ten unusable batches raise `CandidateExhausted`; no word is invented and no
Placement is spent. Any valid Candidate keeps the Game running to its normal
win or Placement Budget limit.

## Board state and Trace

Every prompt groups the current Board into Start Side, Target Side, and floating
words using the current Links. It includes Links, Placements left, a don't-repeat
list, and each Unlinked Placement's best near-miss. Unplaced Candidates remain
in the Trace; they enter a prompt only as feedback within the same regeneration.
The Knowledge Base prompt block is absent while the Knowledge Base is off.

The Anchor Pair has the highest observed cross-Side Pair Score. The initial
pair's unobserved score is `null`, not zero. Ties follow Board order. After two
Placements without a new Link, the Agent advances to the next-ranked pair,
wrapping when needed. A Linked Placement resets the search to the best pair.
Each turn recomputes the Sides from current Links, including after evictions.
A new Agent starts at the best current pair; Anchor Pair state is held in memory.

`Agent(..., nudge="generic-verbs")` turns on a Nudge (`prompts.NUDGES`): on a Stuck
turn, the one that advances the Anchor Pair, the Board state gets a `tip` saying that
everyday verbs with many meanings (like set or take) can Link to many words.
Regenerations in that turn keep it. A nudged Agent's turns
record `nudge` (`true` or `false`); without a Nudge, the prompt and the turn have
neither key.

`Agent(..., lessons=book.lessons)` shows a book of Lessons (`kb.lessons.render`) in the
system prompt after the rules card, on every request, regenerations included. The
Agent's `lessons` may change between Games (run-trial `--lessons learn` sets it after
each writer call). With lessons on, each turn records `lessons`, the ids in its
prompt. An empty book leaves the prompt as it is without lessons. With `lessons=None`
(the default) the prompt and the turn are unchanged.

Each `turn` records the Anchor Pair, raw and normalized Candidates, intended
Links, filter reasons, batch numbers, requested pick, selected word, output
errors, regeneration, and per-call plus total LLM billing and latency.
The following `placement` event records the Links actually added and evicted.
Runner commands belong to their subsequent slices.

## Generators (c) and (J)

Both propose ten Candidates and place the one with the highest value
V = P_S·P_T + λ(P_S·m_T + P_T·m_S), with λ = 0.5 and τ = 0.25 by default
(`Agent(..., lam=, tau=)`). They differ only in where the probabilities come from.

- **(c)** adds `p_start` and `p_target` to each Candidate: its own probability of
  Linking to at least one Start Side word and one Target Side word. Code uses
  P_S = m_S = `p_start` and P_T = m_T = `p_target`. It makes no Jev calls.
- **(J)** asks Jev `typesafe/jev-1.14-20261014` the `turn_batched` question from
  issue #7: one request per Start Side and Target Side word, sent in parallel, with
  state `{board_word, candidates}`. Floating words are not scored. Raw p goes through
  the calibration map. P_S = 1 − ∏(1 − p) over a Side, and m_S is the highest p.
  Answers are cached per (Board word, Candidate) for the Game, so a repeated
  Candidate costs nothing. The calibration map must be for the Jev client's model.

```python
from linxicon_agent.jev.calibration import CalibrationMap
from linxicon_agent.jev.client import JevClient
from linxicon_agent.jev.fit import map_path

with OpenRouterClient() as llm, JevClient() as jev:
    agent = Agent(llm, generator="J", jev=jev, calibration=CalibrationMap.load(map_path()))
```

If the best surviving Candidate has V ≥ τ, it is placed (`selection_reason="best_value"`).
Otherwise the one regeneration runs. Its prompt lists the first batch with each word's
V or filter reason. After that, the best Candidate across both batches is placed
(`"best_of_both"`); the agent never quits early. Each scored Candidate in the Trace
carries P_S, P_T, m_S, m_T and V, and for (J) also `p_raw` and calibrated `p` per Side
word. A (J) turn adds a `jev` block: input tokens, cost, the turn's wall-clock wait for
Jev (`latency_ms`; its calls overlap), each call's billing and latency, `usage_complete`, and the map's `calibration_sha256`.
`JevClient` takes the same `before_call` and `on_usage` hooks as `OpenRouterClient`.
A Jev failure stops the turn like an LLM API failure: an incident and no Placement.
The Decisions API has no sampling parameters, so none are sent.

### Calibration map

`uv run fit-calibration` fits the map on the prototype's 36 labeled turns
(`data/calibration/oracle_turns.jsonl`, 724 unique pairs, 263 Links). It is an
isotonic (pool-adjacent-violators) fit of the oracle Link outcome on raw p, applied
piecewise-linearly and flat outside the fitted range. The first run asked Jev 108
batched requests ($0.0095) and saved them to
`data/calibration/typesafe_jev-1.14-20261014.answers.jsonl`. A rerun refits from
those saved answers at no cost. The map file records the model, the pair count and
a `source_sha256` of its inputs. Its own SHA-256 goes into every (J) turn.
A new Jev model needs a new map: delete nothing; run `fit-calibration --model <id>`.

## Knowledge Base

`linxicon_agent/kb/store.py` (spec §6, issue #8). Each agent has its own private
`KnowledgeBase`, stored as one append-only JSONL file. Each line is one observation
tagged with its Game id, Game type and day:
- `{"kind": "game"}` marks a recorded Game.
- `{"kind": "pair", "a", "b", "score", "linked"}` is a Pair Score from that Game. `a` and `b`
  are sorted, and `linked` says whether the Link was drawn when the pair was scored.
- `{"kind": "invalid", "word"}` is a word Refused as invalid.

| Condition | Open with |
|---|---|
| off | `KnowledgeBase.off()`: every lookup is empty, there is no prompt block, and nothing is written |
| Daily-learned | `KnowledgeBase.open(path, before=day, writable=True)` on a new file |
| Practice-frozen | `KnowledgeBase.open(checkpoint, before=day)` on Warm-up Checkpoint 25: read-only, and a write raises `PermissionError` |
| Practice + Daily | `KnowledgeBase.fork(checkpoint, path, before=day)`: a copy of Checkpoint 25, never over an existing file |

In the Roster config these are `kb = "practice-frozen"` and `kb = "practice-daily"`; `players.open_kb` finds the
Player's generator's Checkpoint 25 in `runs/practice-train/<generator>/checkpoints/25.jsonl`, which `run-train`
writes.

`before=day` hides Daily lines dated that day or later, including ones the same
object writes, so a Daily on day d sees the KB as it stood after day d−1. Practice
lines, such as a Warm-up Checkpoint's, are always read, even if the Checkpoint was
finished that same day. Practice runs open the KB with no `before`, so each game sees the
writes of the games before it. `record_game(trace_events, game_id=, day=)`
writes a Game from its Trace. It raises without a `game_end`, so an unfinished or
crashed Game writes nothing. A Game stopped by `CandidateExhausted` counts as completed
(unsolved, spec §7) and is written. Recording a Game id a second time adds nothing. The
runner calls it after `play_game` returns. The Agent never writes.

Lookups: `pair_score(a, b)`, `known_partners(word, n)` (score ≥ 0.3995, strongest
first), `hub_words(n)` (most distinct drawn Links, ties alphabetical) and `is_invalid`.
`hints(observation)` builds the prompt's `knowledge_base` block, in this order:
- `known_bridges`: words known to Link to a Start Side word and a Target Side word.
- `known_partners`: up to 5 per word, for the start word, the target word and the
  8 most recently Linked Side words.
- `hub_words`: up to 10.

Board and Refused words are dropped from all three. Each turn's Trace has
`kb_hints` (the block as sent) and `kb_hint`, the kind of hint that named the placed
word: `bridge`, then `partner`, then `hub`, or `null`.

For (J), a known Pair Score replaces Jev's p for that pair: 1 if it is ≥ 0.3995,
otherwise 0. Jev is asked only about pairs the KB doesn't know. Each Candidate records
`p_kb` (the known scores), `p_raw` (Jev, for the other pairs) and the final `p`. For (c), the KB
reaches the agent only through the prompt.

## Verification

`uv run pytest tests/test_agent.py tests/test_openrouter.py tests/test_value_agents.py` runs complete Fake
Games through the real Agent and OpenRouter client with deterministic HTTP
responses. It makes no live API calls and needs no credentials. The suite covers
both baselines, filtering precedence, regeneration, Anchor Pair switching,
Game-state prompts, Trace billing, and provider failures.

The client contract follows OpenRouter's [API reference](https://openrouter.ai/docs/api/reference/overview),
[structured outputs](https://openrouter.ai/docs/guides/features/structured-outputs),
and [usage accounting](https://openrouter.ai/docs/cookbook/administration/usage-accounting).
