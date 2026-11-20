# Generic-verb probe

Which words can Link with many unrelated words, and do the agents ever try them? An offline probe from 2026-11-19, written up for S13 ([#27](https://github.com/cgi-joe/linxicon_agent/issues/27)) to cite. It led to the generic-verb [Nudge](../CONTEXT.md) and its Trial Agents (`trials/nudge-*.toml`), which have not played yet.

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

## Proposed evaluation (not run; waits for Joe's go-ahead)

**Recommended:** a paired comparison on a fresh pair set with the KB off. 20 pairs × 4 Trial Agents = 80 Games. At Practice-eval's cost of about $0.008 per (c)-off Game and $0.010 per (J)-off Game, that comes to about $0.75 against the $5 trial cap, which had $1.58 spent in total as of 2026-11-19. Don't run it while `run-daily` runs.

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
