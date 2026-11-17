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

## Smoke test

Checks the Linxicon adapter against the live site (spec §3) on Practice Games only. It never touches the Daily. Results go in [`smoke-test.md`](smoke-test.md).

```bash
uv run smoke-test                                         # ~250 requests, ~5 min
uv run smoke-test --day-old runs/smoke/<ts>/day_old.json  # at least 24 h later, from the same directory
```

- It plays on one fresh cookie (`runs/smoke/<ts>/jar.json`). It finds a winning bridge with the offline oracle (`update-semantics`), wins a round, retries it, fills a round to the 50-word cap to lose it, retries that, and retries 20 more times. It prints `PASS`/`FAIL` per check and exits non-zero if any fails.
- Every raw response is saved to `runs/smoke/<ts>/responses/`. Those are the source for the test fixtures in `tests/fixtures/linxicon/`. Oracle scores are cached in `runs/smoke/oracle_cache.json` and shared by all runs, so a rerun costs fewer requests. `runs/` is not committed.
- If no pair yields a bridge (`found a winning bridge` FAIL), the run tries up to 5 Practice pairs and stops trying new ones after 250 requests. Rerun it: the cache makes the next attempt cheaper.
- It ends by leaving a round with one Placement and writing `day_old.json`. Run the `--day-old` check on that file a day later. It writes `day_old_result.json` next to it.
