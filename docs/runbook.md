# Runbook

Operator commands for running the experiment. Terms follow [`CONTEXT.md`](../CONTEXT.md). Each slice that adds an operator command adds its section here.

## Record the Daily pair

Linxicon keeps no archive: once the Daily Game rolls over at **00:00 UTC**, yesterday's pair is gone for good. Record each day's pair (`gameId`, start word `tl`, target word `br`) as soon after the rollover as you can, and in any case before the next one.

From the repo root:

```bash
uv run record-daily
git add data/daily_pairs.jsonl
git commit -m "Record Daily #<gameId>"
git push
```

- It loads `https://linxicon.com/play/daily` with a fresh anonymous cookie and reads the pair from the page. It places nothing.
- It appends one JSON line to `data/daily_pairs.jsonl`: `date` (UTC date of the server response), `game_id`, `tl`, `br`, `similarity` (their Pair Score), `recorded_at`.
- Re-running on the same day is safe. It prints `already recorded` and leaves the file unchanged.
- It exits non-zero and writes nothing if:
  - the page format has changed (no single game/starters payload found). Check the site and fix the parser in `linxicon_agent/runner/record_daily.py`.
  - the game is already recorded with a different pair. Investigate before touching the file.
- Run just before midnight UTC and you get the day that is ending. That is fine if it was not yet recorded. Run again after the rollover for the new day.

`run-daily` will record the pair itself once it exists (S3); until then this is a manual daily step.
