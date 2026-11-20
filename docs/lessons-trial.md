# Lessons trial

Can a Knowledge Base that learns general [Lessons](../CONTEXT.md), rather than Pair Scores, help on pairs it has never seen? Designed on 2026-11-20. Nothing has played yet.

## Why

The Pair-Score Knowledge Base can't help on new pairs:

- **Words rarely come back.** Of the words in Checkpoint 100, only 195 of (c)'s 1,221 and 155 of (J)'s 1,369 occur in more than one Game. On Practice-eval, bridge hints appeared on about 1 turn in 300.
- **Even the best case gains little.** In the seen-pair trial (#48), where the KB held the pair's own earlier Game, it saved about 2 Placements per Game for (c) and 6 for (J). Most of that was recall of the trainer's own words.
- **Hub words reflect the agents' habits.** See [`generic-verb-probe.md`](generic-verb-probe.md).
- **The KB holds a pattern it never uses.** About 40% of Checkpoint 100's above-threshold Pair Scores are exactly 0.4, 0.6 or 1.0, which suggests WordNet sense relations. That pattern carries over to new pairs; a remembered word pair doesn't.

Lessons follow the insight-list designs in [`research/agent-experience-memory.md`](https://github.com/cgi-joe/linxicon_agent/blob/research/agent-experience-memory/docs/research/agent-experience-memory.md) (ExpeL, ACE, Dynamic Cheatsheet).

## Decisions (Joe, 2026-11-20)

| Question | Decision |
|---|---|
| Claim tested | Lessons beat no KB on new pairs. Lessons vs. the Pair-Score KB comes later, only if this shows a gain. |
| Words in lessons | A rule may not name the Game's words. Up to 3 `examples` may. |
| Writer | The Player's own model (Haiku 5.5). A second (b) arm has Sonnet 5.5 write, so that a null result can be told apart from a weak writer (DC and ACE report weak writers produce harmful memories). |
| Exploration (deliberately trying new words) | Not in this trial. It would confound lessons with exploration. |
| Generators | (b) and (J), both KB off |
| Roster | Trial only. `run-daily` refuses Lessons settings. |
| Where lessons come from | Online: each arm replays Practice-train pairs 1–25 with `--lessons learn`. Each Game plays with the lessons learned so far. |
| During evaluation | Frozen at the book after Game 25 (`--lessons ro:<path>@25`) |
| What the writer reads | A compact summary: start, target, result, then each Placement's outcome and best Pair Score (marked when it clears 0.3995), plus the current book with ids and counts |
| Updating | Edit operations, never a rewrite, as in ExpeL and ACE: `ADD` (count 2; a full book of 8 takes one only if it replaces a lowest-counted lesson), `EDIT` (+1), `UPVOTE` (+1), `DOWNVOTE` (−1, removed at 0). Code applies them and refuses bad ones. |
| Where lessons go in the prompt | The system prompt, after the rules card, on every turn. Ids and counts are not shown. |

## How it works

- `linxicon_agent/kb/lessons.py`: `LessonBook` (edit rules, store, `learn`), `game_summary` and `render`.
- `run-trial --lessons learn` starts from an empty book, so Game 1's prompt is the baseline's. After each completed Game, one writer call is made and `runs/trials/<name>/<run>/lessons.jsonl` gains a line: the applied and refused operations, the writer's `request_id`, any `error`, and the whole book after that Game. If the writer's answer is unusable, the book stays as it was and the line records the error. If the writer request fails, the run stops.
- `run-trial --lessons ro:<path>[@n]` plays with the book as it stood after Game n, and writes nothing. The manifest records the book and its `lessons_sha256`.
- Each `turn` event has `lessons`, the ids of the lessons in its prompt. Writer calls go in the ledger tagged `call: "lessons"`, under the trial cap.

## Runs (not yet played)

Waiting on OpenRouter credit (the last trial ended with `402`) and a higher `trial_cap_usd` (about $10).

```bash
# 0. The evaluation pairs, recorded before any training (disjoint from every other set)
uv run record-pairs --set lessons --n 30

# 1. Training: 25 Practice-train Games each, learning
for p in lessons-b-haiku lessons-b-sonnet lessons-J-haiku; do
  uv run run-trial --player trials/$p.toml --games practice-train:1..25 --lessons learn
done

# 2. Evaluation on the lessons set: each lessons arm frozen after Game 25; each baseline twice
uv run run-trial --player trials/lessons-b-haiku.toml  --games set:lessons --lessons ro:runs/trials/lessons-b-haiku/<train run>/lessons.jsonl@25
uv run run-trial --player trials/lessons-b-sonnet.toml --games set:lessons --lessons ro:runs/trials/lessons-b-sonnet/<train run>/lessons.jsonl@25
uv run run-trial --player trials/lessons-J-haiku.toml  --games set:lessons --lessons ro:runs/trials/lessons-J-haiku/<train run>/lessons.jsonl@25
uv run run-trial --player trials/lessons-b-off.toml --games set:lessons   # twice
uv run run-trial --player trials/lessons-J-off.toml --games set:lessons   # twice
```

Training and evaluation runs of an arm share `runs/trials/<name>/`. Tell them apart by the manifest's `lessons` (`learn` vs. `ro:…`). Don't run during `run-daily`. Detach long runs (`setsid nohup …`).

**Estimated cost.** Training is 75 Games plus 75 writer calls, about $0.70. Evaluation is 210 Games, about $1.80 at Haiku prices plus Jev. That's roughly $2.50 in total.

## What counts as a result

- **Primary:** Placements per Game, with a loss counted as 48, paired by pair. A lessons arm shows an effect only if it beats *both* of its baseline runs (paired Wilcoxon, with a CI). Beating one baseline run counts as no evidence: two identical runs have differed by 4.8 Placements per Game.
- **Supporting:** solve rate, Unlinked and Refused Placements per Game, and whether lessons show up in the placed words. For example, a lesson about words with many senses should be followed by more such words being placed.
- **Writer comparison:** `lessons-b-sonnet` vs. `lessons-b-haiku` separates "lessons don't help" from "Haiku writes poor lessons."
- **Also report:** each final book (verbatim), how many operations were refused and why, and how many writer answers were unusable.
