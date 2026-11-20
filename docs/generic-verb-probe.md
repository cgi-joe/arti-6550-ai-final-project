# Generic-verb probe

Which words can Link with many unrelated words, and do the agents ever try them? An offline probe from 2026-11-19, written up for S13 ([#27](https://github.com/cgi-joe/linxicon_agent/issues/27)) to cite. It led to the generic-verb [Nudge](../CONTEXT.md) and its Trial Agents (`trials/nudge-*.toml`). Their evaluation on 2026-11-20 found the agents ignore the tip ([Evaluation](#evaluation-2026-11-20)).

The scripts and their output are in `runs/kb-analysis/` in the main checkout (`runs/` is not committed). Each one takes the runs directory as its argument:

- `probe.py` → `probe.json`: the Oracle probe below. It calls `update-semantics`, so it is offline analysis only (spec §1), and caches scores in `runs/oracle_cache.json`.
- `hubs.py`: which placed words score over the Link threshold broadly, from every Placement's scores in every Trace.
- `kb_use.py`: how often the Checkpoint Players' Placements came from a KB hint on Practice-eval.

## Findings

**1. Everyday verbs with many meanings clear the Link threshold with more unrelated words than other words do. Abstract nouns don't.** The Oracle scored 59 words against a panel of 48 Practice start and target words: the 40 from the 20 Practice-eval pairs, and 8 from Practice-train pairs 1–4. ("go" was also on the list, but it is too short to be a word in Linxicon.) A pair clears the Link threshold at a Pair Score of 0.3995 or more. Whether it becomes a Link depends on the Board.

| Group | Words | Mean Pair Score | Share of panel words over the threshold | Pairs over the threshold |
|---|---|---|---|---|
| Everyday verbs | 14: set, take, make, give, break, draw, … | 0.092 | 7.9% (draw 15%) | 53 |
| Abstract nouns | 29: concept, idea, connection, time, system, … | 0.074 | 3.3% (most 0–2%; change 15%) | 46 |
| Words the agents reuse | 6: idiom, phrase, vocabulary, plan, record, measure | 0.056 | 0.7% | 2 |
| Specific nouns | 10: giraffe, violin, glacier, … | 0.022 | 0% | 0 |

50 of the verbs' 53 pairs over the threshold score exactly 0.4 (22), 0.6 (20) or 1.0 (8), which looks like WordNet sense relations. Examples: break/founder 1.0, take/issue 1.0, set/boundary 0.6. Words with many senses collect many such pairs.

**2. The agents never try them.** Across all 648 Traces under `runs/` on 2026-11-19 (4006 distinct placed words in 136 distinct Games, not counting the seen-pair trial), take, make, give, time, way and state were never placed. Set was placed in 2 Games and put in 1.

**3. The Knowledge Base can't discover them.** Checkpoint 100's `hub_words` are topic clusters. (J)'s are court, trial, lawsuit, litigation, verdict, and (c)'s are idiom, phrase, vocabulary, parlance. Ranking Checkpoint 100's words by the number of distinct Games they were Linked in (its `pair` lines with `linked: true`; no script in `runs/kb-analysis/` does this) gives the same clusters: (c) phrase, chronicle, idiom, vocabulary; (J) record, trial, verdict, court. Those words reflect the agents' habits, and in the probe they clear the threshold with 0–2% of the panel. The bottleneck is that agents never try the verbs, not how hubs are ranked.

**4. Expect a modest payoff.** An everyday verb clears the threshold with about 8% of panel words, but (c)-off's and (J)-off's own Placements Linked 85% and 84% of the time on Practice-eval. A generic verb is a fallback for a Stuck turn, not a better word in general.

### Caveats

- The panel happens to include "put" and "force", which flatters set (set/put 1.0) and make (make/force 0.6) slightly.
- The groups' word lists were picked by hand, and the panel is small: 48 words, 40 of them Practice-eval endpoints.

## The Trial Agents

`nudge = "generic-verbs"` is an opt-in Player setting (see the runbook's `run-trial` section). On a [Stuck turn](../CONTEXT.md) (2 Placements without a new Link, when the agent moves on to the next Anchor Pair) it adds this tip to the prompt's Board state:

> Everyday verbs with many meanings (like set or take) can Link to many words; consider some.

The tip is general knowledge any human player has (spec §1). Nothing from the Oracle enters a prompt. A nudged Player's `turn` events carry `nudge: true` or `false`.

| Trial Agent | Forks | Nudge |
|---|---|---|
| `trials/nudge-c.toml` | `c-off` | on |
| `trials/nudge-c-baseline.toml` | `c-off` | off |
| `trials/nudge-J.toml` | `J-off` | on |
| `trials/nudge-J-baseline.toml` | `J-off` | off |

## Evaluation design

**Run (see below):** a paired comparison on a fresh pair set with the KB off. 20 pairs × 4 Trial Agents = 80 Games. At Practice-eval's cost of about $0.008 per (c)-off Game and $0.010 per (J)-off Game, that comes to about $0.75 against the $5 trial cap, which had $1.58 spent in total as of 2026-11-19. Don't run it while `run-daily` runs.

```bash
uv run record-pairs --set nudge --n 20     # places nothing
for t in nudge-c nudge-c-baseline nudge-J nudge-J-baseline; do
  uv run run-trial --player trials/$t.toml --games set:nudge
done
```

**Cheaper:** `--audit-eval` on the closed Practice-eval Set with only `nudge-c` and `nudge-J`, reusing `c-off` and `J-off`'s Practice-eval Traces as a free baseline. But the probe's panel is mostly Practice-eval endpoints, and the report lists every audit. The fresh pair set is cleaner.

**Metrics:**

- Placements per win, paired by pair
- solve rate
- Link rate on nudged turns vs. Stuck turns without the Nudge
- how often the placed word was an everyday verb

A baseline Trace has no `nudge` flag. Its Stuck turns are the ones where the Placements since the last Linked one (or since the Game's start) number 2, 4, 6, …

## Evaluation (2026-11-20)

The recommended design ran as written, on the 20-pair set `runs/pairs/nudge`, with the KB off. It was 80 Games for $0.66. Logs are in `runs/nudge-logs/` and the script is `runs/nudge-analysis/report.py` (`python3 -I runs/nudge-analysis/report.py runs`). Results were posted to [#27](https://github.com/cgi-joe/linxicon_agent/issues/27#issuecomment-7050999087).

| Trial Agent | Won | Mean Placements (loss = 48) | Median |
|---|---|---|---|
| nudge-c | 20/20 | 9.8 | 8.5 |
| nudge-c-baseline | 19/20 | 12.2 | 10 |
| nudge-J | 20/20 | 12.2 | 10.5 |
| nudge-J-baseline | 19/20 | 12.8 | 9.5 |

- **Paired, Nudge minus baseline:**
  - (c): fewer Placements on 10 pairs, more on 7, tied on 3. Mean −2.3, Wilcoxon p = 0.23.
  - (J): same split, 10 / 7 / 3. Mean −0.6, p = 0.83.
  - Each baseline lost the same pair (surprised/administrator). That one loss accounts for most of (c)'s difference.
- **The tip was ignored.** On the 14 nudged turns, the agents proposed 220 Candidates. None was an everyday verb, and none was placed. Across all 80 Games the probe's verbs were placed twice, both on turns without the Nudge.
- **Stuck turns are rare:** 5–12 per 20 Games, 3–5% of turns.
- **The baseline Stuck turns can be trusted:** the reconstruction rule above matched the nudge flag on all 441 nudged-arm turns.

**Conclusion:** a one-line prompt tip doesn't change what Haiku proposes, so the differences in the table are run-to-run noise. Using the verbs would take a change to Candidate generation, such as adding them to the list on Stuck turns. That is not planned.
