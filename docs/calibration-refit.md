# Calibration refit: does an honest Jev map make (J) play better?

**Question.** Jev's shipped calibration map was fit on the prototype's 724 Board-word pairs. On the words (J) actually places, it is over-confident in the middle: raw 0.7 maps to 0.59, but those words Link about 24% of the time (report artifact 8; #27). The pool-size probe (`docs/pool-probe.md`) suggested that this miscalibration in the middle is what limits (J). Refit the map on placed words, and does (J) improve?

**Answer: the refit fixes calibration and changes how (J) plays, but not how well.** Over 60 Games against 60 baseline Games on the same 30 pairs, refit minus baseline is +0.2 Placements per Game (95% CI −3.0 to +3.4, p = 0.85), and solves are tied at 57/60. (J) picks safer words that Link more often, and it attempts fewer bridges. The two effects cancel.

## The refit

`uv run refit-calibration` writes `data/calibration/typesafe_jev-1.14-20261014.placed.json`. It uses the same isotonic fit as the shipped map, on different data:
- **Data:** each placed word's raw Jev p against each Anchor word that has no KB Pair Score, labelled by whether the Pair Score cleared the Link threshold.
- **Training Games:** every Roster (J) Game outside Practice-eval (116 Games, 3,345 pairs, 926 Links), so Practice-eval stays held out.

| | Held-out Brier (Practice-eval placed words) | Held-out ECE |
|---|---|---|
| Shipped map | 0.132 | 0.136 |
| Refit (isotonic) | **0.101** | **0.015** |
| Refit (Platt, logistic) | 0.101 | 0.017 |

**The map's shape (raw p → calibrated p):**

| raw p | shipped | refit |
|---|---|---|
| 0.3 | 0.04 | 0.01 |
| 0.5 | 0.22 | 0.04 |
| 0.7 | 0.59 | 0.24 |
| 0.9 | 0.91 | 0.88 |

**Two side results:**
- **Ties come from Jev, not the map.** Jev's raw p has only about 100 distinct values (two decimals), so a smooth Platt curve doesn't remove ties. Isotonic is kept: it is the shipped method and fits as well.
- **τ has to move with the map.** The refit lowers V everywhere: with τ = 0.25 only 35% of first batches would clear it, against 56% with the shipped map. More regeneration means more Candidates, which the pool-size probe found hurts. So the fit also records `tau_matched` = 0.0736, the τ at which the same 56% of first batches clear it, and the Trial Agent uses it.

## Offline replay: what the refit changes (no spend)

**Method.**
- Every Practice-eval (J) Trace turn (2,260 turns) was re-ranked under each map, over the Candidates that turn actually scored. Re-ranking under the shipped map reproduces 100% of the actual picks.
- The new pick was scored on linxicon.com (the Oracle) and compared with the old pick's real Pair Scores on the same Board.
- The replay used an exploratory fit on the same data with τ = 0.0715 (the saved map's τ is 0.0736).

**Result.** The refit changes the pick on 31% of turns (706). Only 3.4% of turns would need a regeneration the Trace doesn't have. On the changed turns:

| Changed picks, paired | Shipped map | Refit | Exact McNemar p |
|---|---|---|---|
| Links to any Side word | 0.60 | **0.88** | 3e-36 |
| Links to both Sides | 0.027 | 0.007 | 0.004 |
| Links to both Anchor words | 0.016 | 0.006 | 0.12 |

**The refit turns (J) into a safe stepper.** Its picks almost always Link, but it nearly stops attempting bridges. The sharp drop it makes in the middle range penalizes exactly the two-sided candidates whose p is moderate on both Sides.

## Game trial

**Setup.** `trials/refit-J.toml` is J-off with `calibration` set to the placed-word map and `tau = 0.0736`. It played two runs of the `lessons` Pair Set (30 pairs), `runs/trials/refit-J/20261123T1929{04,10}Z`. The comparison is with `lessons-J-off`'s two baseline runs on the same pairs (Nov 22, same agent code). The trial cost $0.76.

| Run | Won | Mean Placements (loss = 48) | Median | Link rate | Unlinked per Game | $ per Game |
|---|---|---|---|---|---|---|
| J-off baseline 1 | 28/30 | 12.4 | 8 | 0.88 | 1.2 | 0.0119 |
| J-off baseline 2 | 29/30 | 12.2 | 8 | 0.87 | 1.5 | 0.0114 |
| refit run 1 | 29/30 | 13.1 | 10 | 0.92 | 1.1 | 0.0129 |
| refit run 2 | 28/30 | 11.9 | 6 | 0.94 | 0.7 | 0.0125 |

**Paired, refit minus baseline** (Placements; negative means refit used fewer):

| | vs baseline 1 | vs baseline 2 |
|---|---|---|
| refit run 1 | +0.7 (CI −2.7 to 4.2, p = 0.17) | +0.9 (CI −2.6 to 4.4, p = 0.60) |
| refit run 2 | −0.5 (CI −4.5 to 3.6, p = 0.45) | −0.3 (CI −4.7 to 4.1, p = 0.34) |
| **pooled, per-pair means** | **+0.2 (CI −3.0 to 3.4, p = 0.85)** | |

- **Noise for reference:** baseline minus baseline is +0.2 (p = 0.78). Refit minus refit is +1.2 with p = 0.04, so a single pair of runs can look significant from noise alone.

**Result.** The offline replay predicted the Link-rate rise: 0.87–0.88 became 0.92–0.94, and Unlinked Placements per Game fell. It didn't turn into fewer Placements. Like the Haiku-written Lessons ("near-synonyms Link"), safer Links don't move the Chain toward the target any faster.

## What it means
- **Calibration isn't what holds (J) back.** An honest map ranks safe one-sided words higher, and those were never the bottleneck. Bridges are rare (2–5% of picks under any map), and the agent's progress depends on them.
- **What's left to try** is whatever puts better bridge words into the Candidate list: a stronger generator (Sonnet: −6.3, p = 0.001), or explicitly asking for words related to both Anchor words. A better score on the same Candidates doesn't help.
- **Caveats.**
  - One Pair Set of 30 pairs and two runs per arm.
  - The τ match is one choice. A lower τ, with more regeneration, wasn't tried, because the pool-size probe found more Candidates hurt.
  - The analysis scripts are in `runs/refit-analysis/` (gitignored, like the other analyses). They were run from `/tmp/refit`.
