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

Pending.
