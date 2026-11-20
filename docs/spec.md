# Linxicon Agent: Implementation Spec

The build-ready spec for the Linxicon agent and its evaluation. Every design decision is locked; building is execution. Terms follow [`CONTEXT.md`](../CONTEXT.md). Each section gists a decision and links the ticket that holds its full detail and rationale — when the two disagree, the ticket wins. The closed decision tickets call Practice Games "Demo Games" (and Practice-train/-eval Sets "Demo-train/-eval"); the terms were renamed to match the site's own name and mean the same thing.

Charted on the map [Wayfinder: Linxicon agent implementation spec](https://github.com/cgi-joe/linxicon_agent/issues/1). **Hard deadline: Dec 6, 2026.**

## 1. Standing constraints

- **Online only**: Players play the live linxicon.com. No offline replica (a Daily-only replay fallback stays in reserve; see §11).
- **Stack**: plain Python (uv), hand-written loop, JSONL Traces. No agent framework. Config in TOML.
- **Models**: LLM = Claude Haiku 5.5 via OpenRouter (reasoning off); Jev via OpenRouter; one key. Evaluation spend target ≈ $25. — [Which LLM on OpenRouter, and what will the experiment cost?](https://github.com/cgi-joe/linxicon_agent/issues/5)
- **Human-equal access**: Players see only what a human sees. `update-semantics`, clue and `validate-word` are forbidden during play (offline `Oracle` only). Below-threshold scores returned after a Placement are allowed.
- **One attempt per Player per Daily Game**, enforced by our harness. Clues off for everyone.

## 2. The game

Link if Pair Score ≥ 0.3995; each word keeps its top-5 Links (older can be evicted); zero-link valid words stay on the Board; won when start and target connect; cap 50 Board words (48 Placements). Daily = fixed pair, Practice = random, both anonymous and automatable. Only today's Daily can be played — no archive. — [How does Linxicon decide whether a link is accepted?](https://github.com/cgi-joe/linxicon_agent/issues/2), [Can Linxicon be played programmatically, by 11 Players on the same Daily Game?](https://github.com/cgi-joe/linxicon_agent/issues/3), [Can past Daily Games still be played?](https://github.com/cgi-joe/linxicon_agent/issues/11)

## 3. Environment and Linxicon adapter

Thin `Environment` protocol (`start(game) → Observation`, `place(word) → PlacementResult`), `LinxiconEnvironment` the only implementation. Observation = whole Board, post-pruning Links, raw per-Placement scores, history, Placements used/left, status, Chain when won. Outcomes Refused (`invalid`|`duplicate`) / Unlinked / Linked; Refused costs a Placement. Environment enforces the Placement Budget.

Adapter: `httpx`; server-function IDs discovered by name from `/_build/assets/*.js` (fail loudly if missing); seroval-literal decoder tested on recorded fixtures; `Origin: https://linxicon.com`; one persisted cookie jar per `(Player, gameType, gameId)`; ≥ 1 s per-Environment gap; idempotent retries reusing `idempotencyKey`. Crash → incident record, default resume from the saved jar. Human plays via CLI relay through the same Environment. — [What is the Environment interface, and how does the Linxicon adapter talk to the game?](https://github.com/cgi-joe/linxicon_agent/issues/6)

**Smoke test** (S1) must confirm: `connections` covers every Board word; a finished game still renders its Board; same-cookie Practice retry works after a won and a lost round, 20 times in a row, and on a day-old round.

## 4. Jev scoring

One `noul` per Candidate ("strongly related in meaning?"), batched one request per Board word over all Candidates; state `{board_word, candidates}`, no game context. AUC 0.94; start at p ≥ 0.6. Raw p goes through an isotonic **calibration map** fit once offline on the 724 oracle-labeled pairs. Jev is pinned to `typesafe/jev-1.14-20261014` (the latest release, chosen in S5) for every run; the map is fit on that model's answers (AUC 0.939) and is valid only for it. — [What Jev questions score a Candidate?](https://github.com/cgi-joe/linxicon_agent/issues/7) (prototype on branch `prototype/jev-scoring`)

## 5. One agent turn

Shared rules card + Board-by-Side prompt aimed at the Anchor Pair (switch after 2 turns without a new Link). JSON output with `intended_links`, no chain of thought; the model's default sampling (planned: temperature 0.7, regeneration 1.0, but no OpenRouter endpoint for Haiku 5.5 accepts `temperature`). Shared filtering (lowercase/trim → `^[a-z]{3,15}$` → on Board → Refused this game → KB `is_invalid` → batch duplicates).

Generators (k = 10 except (a)): (a) places 1 word; (b) proposes 10 and picks; (c) proposes 10 with self-reported P_S/P_T; (J) proposes 10, Jev scores them. (c) and (J) share V = P_S·P_T + λ(P_S·m_T + P_T·m_S), λ = 0.5, τ = 0.25; below τ regenerate once, then place the best across both batches. Never quit early: while no Candidate survives filtering (any generator), regenerate up to 10 batches per turn; these don't count as the below-τ regeneration. KB enters as prompt hints only (known bridges, partners, hubs), no bypass. — [What happens in one agent turn?](https://github.com/cgi-joe/linxicon_agent/issues/9)

## 6. Knowledge Base

Private per agent. Stores Pair Scores (all observed, with per-game `linked` flag) and invalid words. One append-only dated file per agent. Lookups `pair_score`, `known_partners`, `hub_words`, `is_invalid`. Writes only after a completed game; day d reads ≤ d−1. Four conditions from two switches (start snapshot × keep writing): off, Daily-learned, Practice-frozen, Practice + Daily. For (J) a known Pair Score overrides Jev; for (c) it is prompt-only. — [What does the Knowledge Base store, and how is it used?](https://github.com/cgi-joe/linxicon_agent/issues/8)

## 7. Evaluation protocol

- **Roster** (11 Players on each Daily Game): (a), (b), (c) × 4 KB conditions, (J) × 4 KB conditions, human.
- **Placement Budget** 48. Statuses `won` / `budget-lost` / `game-cap-lost`.
- **Practice-train Set** 100 pairs played by (c) and (J) with KB on (`run-train`, on the Roster's spend cap); **Warm-up Checkpoints** at 5, 10, 20, 25, 50, 75, 100. Daily Practice-frozen uses **Checkpoint 25**; Practice + Daily starts from a copy. All recorded pair sets are disjoint (Pilot pairs included).
- **Practice-eval Set** 20 pairs: KB-off ladder ((a), (b), (c)-off, (J)-off) and every Checkpoint × {(c), (J)} frozen (`run-eval`, on the Roster's spend cap; it writes the closed marker once all 18 Players have finished). No human on Practice Games.
- Shared Practice pairs via same-cookie retry; if the smoke test fails, fresh unpaired pairs and unpaired statistics.
- **Pilot**: 5 Practice Games (outside both sets) with (c)-off and (J)-off; may only adjust budget, τ or set sizes. No λ/τ grid search. Plus a **repeat check**: (a) and (b) each play the same 3 Practice pairs 5 times (same-cookie retry), so the report can give within-pair variance, i.e. how much of the spread is the model's sampling rather than pair difficulty.
- **Daily ops**: record pair after 00:00 UTC → human plays → `run-daily` runs the 10 agents in parallel behind a global ~2–3 req/s limit; agents may run first but stay silent until `--human-done`. A missed day is missing for everyone.
- **Trace**: one JSONL per (Player, Game) + run manifest; event lines `game_start`, `turn`, `placement`, `incident`, `game_end`.
- **Metrics**: solve rate (Wilson 95% CI), Placements per game (solved-only and all-with-unsolved-at-48), Chain length (solved), cost and latency (agents), and the share of Candidates filtered by reason (how often a generator repeats a Board word or a Refused word). Outcomes are reported separately as won / budget-lost / game-cap-lost / **stopped** (`CandidateExhausted` after the batch cap in §5); a stopped Game counts as unsolved at 48 Placements. Other incidents (API, billing, site) are infrastructure: resumed or rerun, never scored. Fixed before the Roster freeze. Paired McNemar/sign and Wilcoxon tests reported as effect sizes with CIs.
- **Report artifacts**: generator ladder; KB grid; (c) vs (J); KB effect by hint kind; cost/latency; learning curves; failure cases with Board renders; optional calibration figure.
- **HTML harness** (milestone 2, `harness`): control panel → play → viewer → compare. The control panel is the browser front end for operator commands (record the Daily pair, `run-daily`, `--human-done`, and others as they land); the commands stay the source of truth. Play is the CLI relay's Game in the browser (same Environment, Game directory and Trace). `browse-games` serves the viewer and compare alone, read-only. Milestone 1 uses the CLI relay and the commands directly.

— [How are all 11 Players run, measured, and compared?](https://github.com/cgi-joe/linxicon_agent/issues/10)

## 8. Roster freeze, Trial Agents, audits, ledger

— [How is the spec sliced into build tickets, and what ships first?](https://github.com/cgi-joe/linxicon_agent/issues/12)

- **Roster freeze**: all 10 Roster agents' configs and commit are frozen at the **first agent Daily run** (one freeze, recorded in the manifest), including the 4 Practice-KB agents that play their first Daily later (Checkpoint 25 is data, not config). A frozen Roster agent is never changed. A promising variant may only **join** the Roster as a new Player from that day on, flagged with its fewer days. Before the freeze, trials are how λ, τ and prompts get tuned.
- **Trial Agents**: any agent configuration outside the Roster, defined in TOML, often forked from a Roster agent. Run with `run-trial --player <toml> --games practice:N | practice-train:i..j | set:<name> [--repeat K] --kb none | ro:<snapshot> | fork:<snapshot>`.
  - Output under `runs/trials/<name>/`; Traces and manifest carry `trial: true`; analysis excludes them by default.
  - KB: none, read-only view of any snapshot (Warm-up Checkpoint or a Roster KB as of day d), or a fork (a copy the trial reads and writes in its own file). Roster KB files are opened read-only by trial code; a trial can never write one.
  - Games: fresh random Practice pairs, Practice-train pairs, or a recorded Pair Set's pairs (`record-pairs`), each pair replayed on its own cookie, `--repeat K` times (the Pilot's repeat check). **Practice-eval is refused** (it is the held-out yardstick, and its pairs replay on the Roster's shared cookie).
- **Audit flags** (bug reproduction, overfitting checks):
  - `--audit-eval` lets a trial play Practice-eval pairs **only after the Practice-eval Set is closed** (a marker written once every Roster Practice-eval run has completed); refuses before that.
  - `--allow-daily` lets a trial play today's Daily **only after the Roster has finished the day and `--human-done` is set**.
  - Both tag Traces and manifest `audit: true` (excluded from analysis by default) and auto-append to the **audit register** `runs/audits.md` (date, config, purpose). The report lists every audit run.
- **Spend ledger**: one ledger file records every OpenRouter call's cost by run. Separate caps: **trials (incl. audits) $5 total**, Roster runs the evaluation budget. The spend guard stops a run that would exceed its cap.
- **Runbook**: `docs/runbook.md` — how to record the Daily pair, the daily routine (human first or blind via `--human-done`), `run-daily`, incidents/resume, `run-trial` (incl. forking a Roster agent and audit flags), and reading the ledger. It grows with the slices; each slice that adds an operator command updates it as part of done.

## 9. Package layout

```
linxicon_agent/
  adapter/    # Linxicon HTTP client, seroval decoder, server-fn discovery, cookie jars
  env/        # Environment protocol, Observation, LinxiconEnvironment, FakeEnvironment, top-5 pruning
  agent/      # prompts, Anchor Pair, filtering, generators (a)(b)(c)(J), V
  jev/        # Jev client, calibration map
  kb/         # Knowledge Base store, lookups, snapshots
  trace/      # Trace writer, manifest, ledger
  runner/     # run-daily, run-practice, run-trial, CLI relay, spend guard, config (TOML)
  harness/    # HTML play / viewer / compare (milestone 2)
  analysis/   # metrics, statistics, report artifacts
```

## 10. Build slices

Each slice is sized for one agent session, built by a Claude session in its own worktree with a PR into `main`, reviewed by Joe. S2, S4, S5, S6 are built test-first (`tdd`) against the `FakeEnvironment`. Up to 3 parallel tracks.

| # | Slice | Depends on | Milestone |
|---|---|---|---|
| [S0](https://github.com/cgi-joe/linxicon_agent/issues/13) | **Daily pair recorder**: script recording today's (`gameId`, tl, br); starts the runbook | — | 0 (today) |
| [S1](https://github.com/cgi-joe/linxicon_agent/issues/14) | **Linxicon adapter + smoke test**: server-fn discovery, seroval decoder, httpx, jars, rate limit, idempotent retry, recorded HTTP fixtures, §3 smoke checks | — | 1 |
| [S2](https://github.com/cgi-joe/linxicon_agent/issues/15) | **Environment + Trace**: Observation, local top-5 pruning/evictions, budget, JSONL Trace + manifest, `FakeEnvironment` from fixtures | S1 types / fixtures | 1 |
| [S3](https://github.com/cgi-joe/linxicon_agent/issues/16) | **CLI relay + `run-daily`**: parallel agents, global rate limit, `--human-done`, incidents/resume, TOML config, spend guard + ledger, `--dry-run` on the Fake (integration test); runbook Daily section | S2 | 1 |
| [S4](https://github.com/cgi-joe/linxicon_agent/issues/17) | **Turn loop core**: OpenRouter client, rules card + state prompt, Anchor Pair, filtering, generators (a), (b) | S2 interface (on Fake) | 1 |
| [S5](https://github.com/cgi-joe/linxicon_agent/issues/18) | **Jev + V**: Jev client, isotonic calibration map, V/τ selection + regeneration, generators (c), (J) | S4 | 1 |
| [S6](https://github.com/cgi-joe/linxicon_agent/issues/19) | **Knowledge Base**: store, lookups, switches, prompt KB block, date filter | S4 (prompt hook) | 1 |
| [S6b](https://github.com/cgi-joe/linxicon_agent/issues/20) | **Trial runner**: `run-trial`, Trial Agent TOML, KB none/ro/fork, Practice-eval refusal, audit flags + register, trial spend cap; runbook trial section | S3, S6 | 1 |
| [S7](https://github.com/cgi-joe/linxicon_agent/issues/21) | **Pilot**: 5 Practice Games with (c)-off and (J)-off via `run-trial`. **Gate: must pass before any agent plays a Daily.** | S1 smoke, S5, S6b | 1 |
| [S8](https://github.com/cgi-joe/linxicon_agent/issues/22) | **Practice-train → Checkpoint 25**: record/replay Practice-train Set, Warm-up Checkpoints | S6, S7 | 1 |
| — | **Milestone 1 = all 11 Roster Players play a Daily Game** | | |
| [S9](https://github.com/cgi-joe/linxicon_agent/issues/23) | Practice-train to 100 + Practice-eval runs (warm-up curve, generator ladder); writes the Practice-eval closed marker | S8 | 2 |
| [S10](https://github.com/cgi-joe/linxicon_agent/issues/24) | HTML harness: control panel + play | S2 | 2 |
| [S11](https://github.com/cgi-joe/linxicon_agent/issues/25) | HTML harness: viewer | S10 | 2 |
| [S12](https://github.com/cgi-joe/linxicon_agent/issues/26) | HTML harness: compare | S11 | 2 |
| [S13](https://github.com/cgi-joe/linxicon_agent/issues/27) | Analysis: metrics, Wilson CIs, paired tests, the 8 report artifacts | Traces | 2 |

Parallel tracks follow the dependency edges: **S0 ∥ S1** first; once S2 lands, **S3 ∥ S4 ∥ S10**; once S4 lands, **S5 ∥ S6** (and S11–S13 alongside).

**Staggered first Daily**: don't wait for all 11. As soon as S3 exists, the human plays Dailies on the CLI relay. Once the pilot passes, 7 Players play each Daily — (a), (b), (c)-off, (J)-off, Daily-learned (c) and (J) (they start empty), and the human. The 4 Practice-KB agents join on the first day Checkpoint 25 exists. Paired tests use the days both Players share.

**Targets** (targets, not hard gates):

| Date | Milestone |
|---|---|
| Nov 16 | S0 recording Daily pairs |
| Nov 18 | Human on the CLI relay |
| Nov 20 | 7 Players on a Daily (Roster freeze) |
| Nov 22 | All 11 on a Daily |
| Nov 30 | HTML harness and Practice-eval runs done |
| Dec 1–5 | Analysis and report |

## 11. Reserve fallback and out of scope

- **Offline replay (Daily only)**: each Daily pair is recorded from day one; a local replica (`update-semantics` + our own top-5/win logic) is built only if a Daily run breaks or a rerun is forced.
- **Out of scope**: search strategy as an experimental axis; other Environments; writing the report and slides; an offline replica as primary evaluation; k sweeps; SFT/RL/prompt optimization; LLM-curated playbooks or exemplars in the KB.
