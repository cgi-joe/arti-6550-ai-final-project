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
that identifier. Requests disable reasoning, require structured-output support,
and use a strict JSON schema. The client makes no automatic retries or model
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
`Agent(..., is_invalid=lookup)` supplies the Knowledge Base filter hook;
without it, that check is off. There is no top-up of a partly filtered batch.

Generator (b) places its normalized `pick` if that word survives. If its pick
is filtered out or absent from the batch, it places the first surviving
Candidate and records `requested_pick` and `selection_reason="pick_filtered"`.
This fills an unspecified case without an extra model call.

An empty batch triggers one regeneration. Its prompt names the failed
Candidates; sampling is the model's default for both calls, because no
OpenRouter endpoint for Haiku 5.5 accepts `temperature`. Invalid JSON, a schema mismatch, or a truncated completion consumes
that same regeneration allowance. An API failure stops the turn immediately.
Two unusable batches raise `CandidateExhausted`; no word is invented and no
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

Each `turn` records the Anchor Pair, raw and normalized Candidates, intended
Links, filter reasons, batch numbers, requested pick, selected word, output
errors, regeneration, and per-call plus total LLM billing and latency.
The following `placement` event records the Links actually added and evicted.
Jev scoring, value selection, Knowledge Base hints, and runner commands belong
to their subsequent slices.

## Verification

`uv run pytest tests/test_agent.py tests/test_openrouter.py` runs complete Fake
Games through the real Agent and OpenRouter client with deterministic HTTP
responses. It makes no live API calls and needs no credentials. The suite covers
both baselines, filtering precedence, regeneration, Anchor Pair switching,
Game-state prompts, Trace billing, and provider failures.

The client contract follows OpenRouter's [API reference](https://openrouter.ai/docs/api/reference/overview),
[structured outputs](https://openrouter.ai/docs/guides/features/structured-outputs),
and [usage accounting](https://openrouter.ai/docs/cookbook/administration/usage-accounting).
