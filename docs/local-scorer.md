# Local scorer trial

Linxicon's FAQ says a Pair Score is the max of a ConceptNet Numberbatch similarity and WordNet relation scores (`docs/research/linxicon-link-rules.md`, branch `research/linxicon-link-rules`). Both sources are public, so the agent can score Candidates locally instead of asking Jev. This trial tests two Trial Agents built on that idea. Terms follow `CONTEXT.md`.

The local scorer never calls the game. Its only data are the public Numberbatch 19.08 English file and NLTK's WordNet 3.0. The spec's human-equal access rule is about `update-semantics`, clues and `validate-word`, and the scorer uses none of them. Like Jev, it is an outside tool a human could also use.

## Fidelity check (offline, no spend)

The check compares the scorer against 206,355 observed Pair Scores: the oracle cache plus every Placement's `scores` in the Traces as of Nov 23. The analysis scripts are in `runs/numberbatch-analysis/` (not tracked).

- **The vector signal is Numberbatch 19.08.** 80% of Pair Scores equal the word vectors' cosine, clipped at 0, to three decimals. 99.7% score at or above it, as the max rule predicts.
- **The fixed scores come from WordNet relations between any senses of the two words:**

  | Game score | Relation | Share of that score's pairs |
  |---|---|---|
  | 1.0 | shared synset | 98% |
  | 0.6 | hypernym, hyponym or derivational form | 90% |
  | 0.4 | sister terms (a shared hypernym) | 70% |

- **Predicting the Link threshold** (Pair Score ≥ 0.3995):

  | Local score | Accuracy | Precision | Recall |
  |---|---|---|---|
  | cosine only | 0.953 | 0.998 | 0.711 |
  | + synset, hypernym, hyponym, derivation, other | 0.971 | 0.972 | 0.848 |
  | + sister terms | 0.976 | 0.925 | 0.929 |

For comparison, Jev's AUC is 0.94, and its calibrated forecasts of 0.5–0.6 Link only 26% of the time (report outline §6.5).

## The scorer

`linxicon_agent/local/scorer.py` computes the local score as max(cosine, the WordNet score). A step map, `data/local/map.json`, turns a local score into p, the chance of a Link. The map is an isotonic fit over the observed Pair Scores, leaving out the model-2x2 pair set's Traces because the trials play that set. Scores of 0.401 or more Link 96.6% of the time. A score of exactly 0.4 (sister terms) Links 62% of the time.

## Trial Agents

- **(N)**, `trials/local-N.toml`: (J)-off with Jev swapped for local p. The LLM still proposes the 10 Candidates. V, τ, the Anchor Pair and regeneration are unchanged. Turns trace `local_score` and `p` per Board word in place of `p_raw`.
- **(P)**, `trials/local-P.toml`: a Chain planner (`linxicon_agent/local/planner.py`) that makes no model calls. Each turn it runs a breadth-first search from the Start Side to the Target Side, over common WordNet words joined by edges with local p ≥ 0.9, and places the first new word. It relaxes the search to p ≥ 0.6 and rarer words if it finds no Chain. Replanning from the current Board each turn handles a Refused or Unlinked word. Spec §11 puts search strategy out of scope, so (P) is reported only as a ceiling, not as a rung of the ladder.

Both play the model-2x2 pair set, the same pairs and cookies as haiku-J and sonnet-J.

## Build

```sh
curl -LO https://conceptnet.s3.amazonaws.com/downloads/2019/numberbatch/numberbatch-en-19.08.txt.gz
uv run build-local-scorer numberbatch-en-19.08.txt.gz   # about 30 s
```

The build writes `data/local/vectors.npy` and `vocab.tsv`, which are gitignored (200 MB), downloads WordNet through NLTK, and refits `map.json`. Run `uv run build-local-scorer` with no file to refit only the map.

## Results

The trials ran on Nov 23, one run per arm, on the model-2x2 pair set (20 pairs). Runs are in `runs/trials/local-P/` and `runs/trials/local-N/`. A lost Game counts as 48 Placements.

| Player | Won | Mean Placements | Refused | Unlinked | Cost per Game |
|---|---|---|---|---|---|
| **local-P** (planner, no LLM) | 20/20 | **2.35** | 0 | 2 | $0 |
| **local-N** (Haiku + local p), 2 runs | 40/40 | **7.48** | 0 | 9 | $0.0035 |
| sonnet-b | 20/20 | 8.30 | 1 | 24 | $0.041 |
| sonnet-J (18 Games) | 17/18 | 9.61 | 1 | 12 | $0.050 |
| haiku-J (the (J)-off baseline) | 20/20 | 13.05 | 4 | 27 | $0.011 |
| haiku-b | 19/20 | 14.65 | 0 | 20 | $0.005 |

Paired Placements, Wilcoxon signed-rank (`analysis.stats.paired_placements`):

| Comparison | Mean difference (95% CI) | Pairs fewer / more / tied | p |
|---|---|---|---|
| local-N − haiku-J | −5.6 (−10.4 to −0.7) | 13 / 5 / 2 | 0.007 |
| local-N − sonnet-b | −0.8 (−5.3 to 3.7) | 10 / 8 / 2 | 0.84 |
| local-N − sonnet-J | −1.4 (−4.6 to 1.8), n = 17 | 8 / 5 / 4 | 0.55 |
| local-P − haiku-J | −10.7 (−16.5 to −4.9) | 17 / 1 / 2 | < 0.001 |
| local-P − local-N | −5.2 (−8.3 to −2.0) | 14 / 1 / 5 | < 0.001 |

- **Swapping Jev for the local scorer** saves Haiku about 5.6 Placements per Game. That is significant, and it is the first single intervention in this project that is. It also matches Sonnet at a twelfth of Sonnet's cost and a third of haiku-J's: (N) pays for Haiku only, with no Jev calls.
- **Unlinked Placements fall from 27 to 5,** which is what a better-matched scorer should do. haiku-J's Unlinked words are Jev's mid-range over-confidence (§6.5 of the report outline).
- **The planner wins every pair in 1–9 Placements,** with no LLM at all: its words come from a fixed vocabulary of about 54,000 common WordNet words, and the search picks among them. Its only misses were 2 Unlinked words. Once the scoring function is known, a plain search beats the LLM at both proposing and judging words, and the LLM's proposals are what separate (N) from (P). (P) is a ceiling that shows how much of Linxicon is a search problem. It is not an LLM result.
- **Rewording Jev's question doesn't close the gap.** Asked the same way, a question that describes the game's test scores AUC 0.882 against 0.881 for the Roster question, while the local scorer scores 0.983 on the same pairs (`docs/jev-game-question.md`, branch `trial/jev-game-question`).
- **(N) holds up on a second run** (`runs/trials/local-N/20261123T220910Z`): 7.45 Placements, against 7.50 for run 1 (run 2 − run 1: +0.05, p = 0.91). The mean of the two runs against haiku-J is −5.6 Placements (CI −11.0 to −0.2, p = 0.037).
- **Caveats:** (P) and haiku-J have one run each. Run-to-run noise elsewhere is about 5 Placements per Game (report outline §6.5). The local scorer copies the game's own scoring sources, so it answers a different question from Jev, which is a general-purpose classifier.

## Shortlist trial: does the LLM add anything on top of the tool?

**Setup.** `trials/local-N-list.toml` is N-off with `shortlist = 20`. Each turn its prompt adds a `suggestions` block: the 20 common words (zipf ≥ 3) with the highest local V toward the two Sides, labelled as coming from "a word-similarity tool". The LLM may use them or propose its own, and V still picks the word to place. The shortlist never includes (P)'s planned Chain, but the one-word bridges it finds rank first. Two runs on model-2x2, `runs/trials/local-N-list/20261123T21{4739,5825}Z`, cost $0.04 in total.

| Player | Runs | Won | Mean Placements | Median | Unlinked | Placed from the shortlist | $ per Game |
|---|---|---|---|---|---|---|---|
| local-P | 1 | 20/20 | 2.35 | 2 | 2 | n/a | $0 |
| **local-N-list** | 2 | 40/40 | **3.43** | 2 | 10 | **135 of 137 (99%)** | $0.0011 |
| local-N | 2 | 40/40 | 7.48 | 5 | 9 | n/a | $0.0035 |
| haiku-J | 1 | 20/20 | 13.05 | 8 | 27 | n/a | $0.011 |

The paired comparisons use per-pair means over each Player's runs:

| Comparison | Mean difference (95% CI) | Pairs fewer / more / tied | p |
|---|---|---|---|
| N-list − N | −4.1 (−7.4 to −0.7) | 15 / 2 / 3 | 0.003 |
| N-list − P | +1.1 (−0.3 to 2.4) | 3 / 8 / 9 | 0.13 |
| N-list − haiku-J | −9.6 (−15.6 to −3.6) | 16 / 2 / 2 | < 0.001 |
| N-list run 1 − run 2 | +0.05 (−0.3 to 0.4) | 2 / 2 / 16 | 1.0 |

- **The shortlist halves (N)'s Placements.** The LLM's own proposals were the bottleneck.
- **The LLM passes the tool's answers through.** It placed a suggested word on 99% of turns, and 76% of all its Candidates came from the shortlist. It roughly ties (P) and is, if anything, a little worse: on pairs 1 and 4 it took 12–14 Placements where (P) took 2 and 9. With good suggestions, the LLM adds no measurable value over the search.
- **It is very stable.** The two runs agree on 16 of 20 pairs. With 99% of words coming from a deterministic list, little sampling noise is left.
- **It is cheap:** $0.001 per Game, a third of (N), because Games are shorter.
- **For the report:** (N-list) is a tool-using agent, and its result supports framing (P) as a ceiling. Once the agent has the game's scoring sources, Linxicon is a search problem, and an LLM layered on top of that search doesn't improve it.
