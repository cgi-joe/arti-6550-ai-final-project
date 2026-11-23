# Jev game question: does wording Jev's question like the game's test help?

**Question.** Jev's Roster question (`strong`, issue #7) asks whether two words are "strongly related in meaning". The game's real test is looser: a Numberbatch similarity ≥ 0.3995, or any WordNet relation, including sister terms (dog/cat), word forms (decide/decision) and antonyms (`docs/local-scorer.md` on branch `trial/numberbatch-fidelity`). Would a question that describes the game's test tell Links from non-Links better?

**Answer: no.** Asked the same way, the two questions are tied (AUC 0.881 for `strong`, 0.882 for `game`). The local scorer reaches 0.983 on the same pairs. No live trial was run.

## Method

`uv run fit-jev-question --question <name>` asks Jev the named question on the calibration refit's training pairs (`docs/calibration-refit.md`):
- **Pairs:** each placed word against each Anchor word that has no KB Pair Score, labelled by whether its Pair Score cleared the Link threshold.
- **Games:** Roster (J) Games outside Practice-eval.
- **Size:** 3,274 unique pairs, 906 of them Linked.

Requests are grouped by Anchor word, up to 10 placed words each, for 767 requests per question. The answers are in `data/calibration/typesafe_jev-1.14-20261014.<question>.answers.jsonl`. `game` cost $0.040 and the `strong` control $0.034.

The `game` question (`jev/client.py` `QUESTIONS`) lists the game's relations with an example of each, and its "true" criterion counts uncommon senses.

## Results

| Scorer | AUC |
|---|---|
| Jev `strong`, the raw p in the Traces (asked in turn batches) | 0.899 |
| Jev `strong`, re-asked in this fit's batches (the control) | 0.881 |
| Jev `game`, the same batches | 0.882 |
| Local scorer, max(Numberbatch cosine, WordNet score) | **0.983** |

- **The wording makes no difference.** Jev appears to judge relatedness much the same way whatever the question says the threshold is.
- **Batching matters a little.** The same question scores 0.899 in the Traces, where each request held one turn's 10 Candidates, and 0.881 when one request held placed words from different turns. Co-Candidates seem to give Jev some context. The comparison above therefore uses only answers asked the same way.
- **Jev's ceiling here is about 0.88–0.90** on the words (J) actually places, below the 0.94 AUC measured on the prototype's pairs (spec §4). The local scorer's lead comes from copying the game's sources, not from the question.

## Not done

- A live (J) trial with the `game` question, because the offline result gives no reason to expect a difference. The fitted maps (`<model>.game.json` and `<model>.strong.json`) are kept so that one could still run, with `calibration` and `tau` set as in `trials/refit-J.toml`.
