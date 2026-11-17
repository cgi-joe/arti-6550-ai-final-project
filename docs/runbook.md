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

## Play the Daily on the CLI relay (human Player)

The human plays each Daily Game through the same Environment as the agents, so their Game gets a Trace like everyone else's. Play it once a day after recording the pair. **One attempt per Daily:** once you place a word, that cookie's Daily is used.

```bash
uv run relay                 # today's Daily
uv run relay --practice      # a Practice Game, e.g. to warm up (never counts)
```

- It records today's pair first (same as `record-daily`; commit `data/daily_pairs.jsonl` afterwards if it changed).
- Each turn it shows the Board by Side: Start Side, Target Side and floating words, with their Links and scores. After each Placement it shows that word's outcome and its score against every Board word. Type a word and press Enter. A blank line places nothing. Typos count: a Refused word still uses one of the 48 Placements.
- After each Placement it saves a screenshot of the game's own page (headless Chrome with your Player's cookie) to `screenshots/NN.png` and `screenshots/latest.png`. Keep `latest.png` open in an image viewer that reloads on change. `--no-screenshots` turns this off. Screenshots need Google Chrome installed.
- The relay never shows clues, `update-semantics` or `validate-word` results (human-equal access, spec §1).
- Everything for one Game lives in one directory: `runs/daily/<gameId>/<player>/` (Daily) or `runs/practice/<player>/<timestamp>/` (Practice). It holds `jar.json` (the cookie: never delete it mid-game), `trace.jsonl`, `manifest.json` and `screenshots/`. `--player` names the Player (default `human`).

### Stopping and resuming

- Ctrl-D or Ctrl-C at the prompt leaves the Game mid-way. Nothing is lost: the Trace is written after every Placement.
- Run `uv run relay` again the same day to resume the Daily from its jar and Trace. A Practice Game resumes with `uv run relay --resume runs/practice/<player>/<timestamp>`.
- On resume, the Trace is replayed and checked against the game's page. If the game took a word that the Trace never recorded (a crash between the two), that word is recovered from the page. Its scores are then only its drawn Links, and the Trace gets a `recovered` incident.
- If the site errors or our Board disagrees with the game (`RulesMismatch`), the relay writes an `incident` line to the Trace, prints the Game directory and exits. Run it again to resume. If it fails again, stop and investigate: don't start a fresh cookie, because that would be a second attempt at the Daily.
- A finished Game (Trace has `game_end`) is refused: one attempt per Player per Daily.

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
