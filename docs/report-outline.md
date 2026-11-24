# Course report: outline and evidence map

This is a working outline for the ARTI 6550 project report: a LaTeX PDF on eLC, due **Dec 6, 2026**. It follows the structure the syllabus asks for (§7, "Project Report"). For each section it lists what the section has to cover, where the facts are, and which numbers to cite. It contains no report prose. The syllabus forbids presenting AI-generated work as your own, so Joe writes the report text.

**Numbers below are a snapshot from Nov 21** (594 scored Roster Games: 34 Daily, 360 Practice-eval, 200 Practice-train). Before quoting any of them, regenerate the tables with `uv run report` (runbook, "Report tables"). The Daily numbers only cover Dailies 1011–1013 and will change most. Terms follow `CONTEXT.md`.

## 1. Background and motivation

- Linxicon: two words, place words until a Chain of Links joins them. Spec §2 and `docs/research/linxicon-link-rules.md` (branch `research/linxicon-link-rules`).
- Why use an LLM agent: generating Candidates is a semantic search problem. LLMs propose related words well but don't give calibrated confidence. Jev is a cheap classifier that does give one. This is the thesis from the proposal (`docs/AI_Project_..._Proposal.pdf`, abstract).
- The same pattern should extend to other semantic search games, such as Semantle and Wikipedia racing (proposal).

## 2. Problem definition

- **Task, inputs and outputs:** a start and a target word go in. Each turn produces one placed word; the Game ends won or lost. Spec §2–3.
- **Environment:** the live linxicon.com site, through the adapter, with the local Board rules mirrored and checked against the server (no `RulesMismatch` in the Pilot). Spec §3.
- **Constraints:** Placement Budget 48, Board cap 50, one attempt per Daily, the spend caps, and the frozen Roster. Spec §1 and §8.
- **Success criteria:** solve rate (Wilson CI); Placements per Game (solved Games only, and all Games with unsolved counted at 48); Chain length; cost and latency. Spec §7, "Metrics".

## 3. Related work

- Agent memory and experience: ExpeL, ACE, Dynamic Cheatsheet and others in `docs/research/agent-experience-memory.md` (branch `research/agent-experience-memory`). These motivate the Knowledge Base and the Lessons design (`docs/lessons-trial.md`).
- Calibration and selective prediction for LLMs, which is the gap Jev fills. Joe's sources.
- Model choice and cost: `docs/research/openrouter-models-cost.md` (branch `research/openrouter-models-cost`).
- To do: the gap statement. No prior agent pairs an LLM generator with a separate calibrated scorer for this kind of word-bridging search.

## 4. Agentic AI formulation

- **Agent workflow** (spec §5; `docs/agent.md`):
  - **Observation:** the Board, the Links, the Chain, the Refused words and the Anchor Pair.
  - **Generators:**
    - (a) proposes 1 word.
    - (b) proposes 10 and picks one.
    - (c) proposes 10 and self-reports P_S and P_T.
    - (J) proposes 10, and Jev scores them.
  - **Joined Players** (from Daily #1016, spec §8; `docs/local-scorer.md`): (N) is (J)-off with Jev swapped for a local copy of the game's Pair Score (Numberbatch + WordNet). N-list is (N) with a 20-word shortlist from that scorer in its prompt. (P) is a Chain planner that makes no model calls, and it is reported only as a ceiling, because spec §11 puts search strategy out of scope.
  - **Value and threshold:** V = P_S·P_T + λ(P_S·m_T + P_T·m_S), with λ = 0.5. Below τ = 0.25 the turn regenerates once.
  - **Filtering:** Candidates that are on the Board, Refused, or malformed are dropped, with up to 10 batches per turn.
  - **Stopping:** won, out of Placement Budget, at the Board cap, or stopped by `CandidateExhausted`.
- **Harness design:**
  - the adapter and Environment (spec §3)
  - the Trace (every turn and Placement as JSONL)
  - the ledger and spend caps
  - Pair Sets and the cookie per pair
  - Trial Agents and audits (spec §8)
  - the HTML harness: control panel, browser Play, the viewer and compare (S10–S12)
- **Memory / KB:** the Pair-Score Knowledge Base, which works through prompt hints only: bridges, partners and hubs. It has four conditions: off, Daily-learned, Practice-frozen at Checkpoint 25, and Practice + Daily. Spec §6. Also Lessons (trial only; see §6.6 below).
- **Capability improvement:** test-time scaling (k = 10 Candidates with a reranker), an external calibrated verifier (Jev), memory (the KB), and tool use (the local scorer as verifier in (N), and also as a word source in N-list). SFT, RL and prompt optimization are explicitly out of scope (spec §11). Say why.
- **Design rationale:** why there is a ladder (a → b → c → J), why the KB only gives hints and never bypasses the generator, why the Roster is frozen, and why Daily evaluation is paired with the human.

## 5. Implementation and deliverables

- Package layout: spec §9. How to run it: the runbook and `README.md`. Dependencies: `pyproject.toml`; Haiku 5.5 via OpenRouter; Jev `typesafe/jev-1.14-20261014`.
- **Representative traces** (the syllabus requires them): pick 1–2 Games in the viewer (`uv run browse-games`) or `/compare`. Show a turn's Candidates, the Jev scores, the filter reasons, the Placement outcome, and a KB hint being used. Artifact 7 (`runs/report/boards/`) has the Board renders.

## 6. Experiments and evaluation

**Datasets.** Spec §7 defines the Pair Sets:
- **Daily:** the live daily puzzle, one attempt per day, paired with the human.
- **Practice-eval:** 20 held-out pairs.
- **Practice-train:** 100 pairs, with Warm-up Checkpoints at 5–100.
- **Pilot:** 5 Games, plus the repeat check.

Every recorded Pair Set is disjoint from the others.

### 6.1 Generator ladder (artifact 1): the main comparison

Practice-eval, n = 20 pairs. Mean Placements per Game with unsolved counted at 48, and solves:

| Rung | Mean Placements | Won |
|---|---|---|
| (a) | 22.3 | 17/20 |
| (b) | 18.6 | 18/20 |
| (c)-off | 15.3 | 20/20 |
| (J)-off | 12.5 | 19/20 |

- Each paired step saves about 3 to 4 Placements: b − a −3.7, c − b −3.3, J − c −2.8. None is significant at n = 20 (all the CIs include 0).
- From the bottom of the ladder to the top, (J)-off uses about 10 fewer Placements than (a).
- Dailies (artifact 1, Daily): only 3 so far, and the human has solved all of them. Quote these only with their CIs.

### 6.2 (c) vs (J), matched (artifact 3): does Jev beat self-report?

- **Practice-eval, KB off:** (J) used 2.8 fewer Placements than (c), with a CI from 3.8 more to 9.4 fewer. Not significant.
- **Checkpoints:** across the Checkpoint pairs the difference sits between −1.0 and +4.0, with no consistent sign.

### 6.3 Knowledge Base (artifacts 2, 4, 6)

- **Warm-up curve:** flat, and its CIs overlap at every Checkpoint.
- **Why:** on random pairs the KB is almost never relevant. Even Checkpoint 100 knew only 10–12 of the 40 eval start and target words, and a bridge hint was offered on about 1 turn in 300. Source: the #27 comment "KB findings from Nov 19".
- **Seen-pair trial** (PR #48): when the KB holds the pair's own Game, (c) saves about 1.8 Placements (p = 0.33) and (J) about 5.8 (p = 0.07). The KB-on runs placed no Refused words, and about half as many Unlinked ones. 78% of the gain is recall.
- **Framing:** the KB effect is how often the KB is relevant times how much it helps when it is.

### 6.4 Cost and latency (artifact 5)

- **Practice-eval, per Game:** about $0.006 for (a) and (b), $0.008 for (c)-off, $0.010 for (J)-off.
- **Wall time:** median about 45–57 s per Game.
- **Filtered Candidates:** (a) has 25% filtered, mostly Board repeats; the generators that propose 10 have 1–7%. The Pilot draft explains why.

### 6.5 Reliability

- **Repeat check (artifact 9, PR #57):** sampling alone accounts for 26% of the spread for (a) and 45% for (b). The same pair can go from a 15-Placement win to a loss at 48.
- **Run-to-run noise:** in the seen-pair trial, two identical runs differed by 4.8 Placements per Game. This is why single-run comparisons at n = 20 aren't trusted.
- **Calibration (artifact 8):** both (c) and (J) are over-confident in the middle. A 0.5–0.6 forecast Links only 26–27% of the time. (J)'s top bin is good: a 0.96 forecast Links 93% of the time. See the follow-up below.
- **Calibration follow-up** ([#27 comment](https://github.com/cgi-joe/linxicon_agent/issues/27#issuecomment-7074482070), `runs/calibration-analysis/refit.py`): a map refit on placed words and scored on held-out Games cuts ECE from 0.138 to 0.022 and Brier from 0.136 to 0.105, over 7,588 forecasts from 272 (J) Games. The current map maps raw 0.7 to 0.59, but those words Link about 24% of the time. Likely causes: selection (V picks the max of 10, a winner's curse), and the prototype's pairs being Board-word pairs rather than Anchor words.

### 6.6 Side trials (component and ablation studies)

These are Trial Agents, outside the Roster. Each is one run per arm unless noted. Spend is on the trial ledger.

| Trial | Question | Result | Source |
|---|---|---|---|
| Seen-pair KB (PR #48), 100 Games, $1.09 | Do known Pair Scores help when the KB covers the pair? | Modestly: (c) −1.8, (J) −5.8 Placements per Game; neither significant | #27 comment "KB findings", finding 2 |
| Model 2×2 (PR #50), 77 Games, $2.05 | Stronger model vs Jev? | The model matters far more. Sonnet (b) vs Haiku (b): −6.3 Placements, 19/20 pairs better, p = 0.001. Adding Jev: −1.6 on Haiku (p = 0.65), −0.5 on Sonnet (p = 0.89). Sonnet costs 4–8× more per Game | #27 comment "Model 2×2" |
| Generic-verb Nudge (PR #49, #54), 80 Games, $0.66 | Does a Stuck-turn tip to try everyday verbs help? | No. Haiku ignored it: 0 of 220 Candidates on nudged turns were everyday verbs. The differences are noise | `docs/generic-verb-probe.md`; #27 comment "Generic-verb Nudge" |
| Oracle probe (offline, no spend) | Which words Link broadly? | Everyday verbs Link with about 8% of random words, against 0.7% for the agents' habitual words, and the agents never place them | #27 comment "KB findings", finding 3 |
| Lessons (PR #53, #59), 285 Games, $3.16 | Does a book of self-written rules transfer to unseen pairs? | No arm beats both baselines. Haiku-written Lessons made (b) worse (+6.3 / +3.9 Placements, p = 0.024 / 0.18): its "near-synonyms Link" rules raise the Link rate but slow progress. A Sonnet writer was neutral and learned a false "stop once linked" rule from a summary without the Chain | `docs/lessons-trial.md` § Results; [#27 comment](https://github.com/cgi-joe/linxicon_agent/issues/27#issuecomment-7075684817) |
| Calibration refit (PR #61), 60 Games + offline replay, $0.76 | Does Jev's map refit on placed words (and τ matched) make (J) better? | No. Held-out ECE 0.136 → 0.015, and the replay changes 31% of picks: they Link more (0.60 → 0.88) but bridge less (0.027 → 0.007). In Games, Link rate 0.87 → 0.93, but Placements +0.2 (CI −3.0 to 3.4, p = 0.85) against two baselines | `docs/calibration-refit.md` |
| Jev game question (PR #63), offline, $0.07 | Does asking Jev the game's real Link test, rather than "strongly related in meaning", separate Links better? | No. AUC 0.882 against 0.881 for the Roster question, asked the same way, on 3,274 placed-word pairs. The local scorer gets 0.983 on the same pairs | `docs/jev-game-question.md` |
| Local scorer fidelity (PR #62), offline, no spend | Can the game's Pair Score be copied from its public sources? | Yes. 80% of 206,355 observed Pair Scores equal the Numberbatch 19.08 cosine to three decimals, and WordNet relations explain the fixed 1.0 / 0.6 / 0.4 scores. It predicts Links with accuracy 0.976 | `docs/local-scorer.md` § Fidelity check |
| Local scorer (N) (PR #62), model-2x2, 2 runs, $0.14 | Does Haiku do better with the local scorer in place of Jev? | Yes, the first significant single intervention: 7.48 Placements against haiku-J's 13.05 (−5.6, CI −11.0 to −0.2, p = 0.037). That ties sonnet-b (8.30, p = 0.84) at a twelfth of Sonnet's cost. Unlinked Placements fall from 27 to 5 (run 1) | `docs/local-scorer.md` § Results |
| Planner (P) (PR #62), model-2x2, no LLM, $0 | How far does a plain search over the local scorer get? | 20/20 won, mean 2.35 Placements (−10.7 against haiku-J, p < 0.001). A ceiling, not a rung | `docs/local-scorer.md` § Results |
| Shortlist N-list (PR #64), model-2x2, 2 runs, $0.04 | Does the LLM add anything when the tool also suggests words? | It halves (N)'s Placements (3.43, −4.1, p = 0.003) and roughly ties (P) (+1.1, p = 0.13). 135 of 137 placed words came from the shortlist: the LLM passes the tool's answers through | `docs/local-scorer.md` § Shortlist trial |

**Framing** (from the #27 comments): Jev is a cheap way to make a weak generator a little better, and a stronger generator does much more at several times the cost. Prompt-only interventions don't help Haiku: it ignores the Nudge, and its own Lessons hurt it. The local scorer changes the picture: once the agent has the game's own scoring sources, a cheap model beats Sonnet, and Linxicon becomes mostly a search problem. A better verifier helps (N), better word proposals help more (N-list), and the planner (P) shows the LLM adds nothing on top of the search.

**Model-2x2 pair set, all Players** (20 pairs, mean Placements, lost = 48): local-P 2.35 · local-N-list 3.43 · local-N 7.48 · sonnet-b 8.30 · sonnet-J 9.61 · haiku-J 13.05 · haiku-b 14.65. A good figure for the report, alongside a few real winning Chains (e.g. pair 18, only → but → think → associate, from (P)).

### 6.7 Failure cases (artifact 7)

- One Board per way to fail: budget-lost, game-cap-lost and stopped, from `runs/report/7-failure-cases.csv` and `boards/`.
- Known failure modes:
  - (a) repeats Board words (Pilot draft).
  - The first-names loop: susie, susan, suzy, ..., with 12 Refused (seen-pair trial, pair 11).
  - The agents never try generic verbs (Oracle probe).

## 7. Conclusion and limitations

- **Findings to state:**
  - The ladder points the expected way at every step, but no single step is significant at n = 20.
  - Jev is cheap and helps a weak generator a little.
  - The KB rarely matters on unseen pairs.
  - Model strength dominates among the LLM-only Players.
  - A local copy of the game's scorer beats both: (N) with Haiku ties Sonnet, and with suggestions (N-list) it nearly ties a planner that uses no LLM at all.
- **Limitations:**
  - small n (20 pairs; a handful of Dailies)
  - one run per arm in most trials
  - run-to-run noise of about 5 Placements per Game
  - Haiku 5.5 doesn't accept `temperature` on OpenRouter
  - Practice pairs are easier than Dailies
  - Link order differs from the server's (#34): it affects only exact score ties and Boards with more than 50 Links, and never wins or Chain length
  - Jev's calibration map was fit on a different distribution: the refit cuts ECE from 0.14 to 0.02, but it doesn't make (J) play better
  - the local-scorer trials ran on the model-2x2 pair set only. The joined Players' Daily results start at #1016 and will be few
  - the local scorer copies the game's own sources, so it answers a narrower question than Jev, which is a general-purpose classifier
  - the Lessons trial: one training run per arm, 25 training Games
- **Not done (say so):**
  - a sign test on Placements; exact McNemar covers solves
  - SFT, RL and prompt optimization, which are out of scope (spec §11)
- **Future work:**
  - put generic verbs into the Candidate list instead of prompting for them (N-list's shortlist shows that the model uses words it is given)
  - Lessons with a writer that sees the Chain, and a longer training period
  - a temperature-capable model
  - larger Pair Sets

## 8. Citations and references

Cite these:
- Linxicon
- Claude Haiku 5.5 and Sonnet 5.5
- OpenRouter
- Jev (TypeSafe)
- WordNet 3.0 (Miller 1995) and NLTK, for the fixed 0.4/0.6/1.0 Pair Scores and the local scorer
- ConceptNet Numberbatch 19.08 (Speer, Chin and Havasi 2017)
- wordfreq (Speer), for the zipf frequencies the planner and shortlist use
- ExpeL, ACE and Dynamic Cheatsheet (agent-experience-memory research)
- the Wilson (1927) and Newcombe (1998) intervals, McNemar's test, and Wilcoxon's signed-rank test
- Playwright and matplotlib

## Checklist before writing

- [ ] Regenerate all tables after the last Daily (`uv run report`); the Daily counts and CIs will change. Table 1b has the joined Players (N-off, N-list, P) from Daily #1016.
- [ ] Choose 1–2 representative Traces for §5.
- [ ] Copy the figures (PNG/SVG under `runs/report/`) into the LaTeX project.
