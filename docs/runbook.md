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

`relay` and `run-daily` record the pair themselves too; commit `data/daily_pairs.jsonl` whenever it changes.

## Play the Daily on the CLI relay (human Player)

The human plays each Daily Game through the same Environment as the agents, so their Game gets a Trace like everyone else's. Play it once a day after recording the pair. **One attempt per Daily:** once you place a word, that cookie's Daily is used.

```bash
uv run relay                 # today's Daily
uv run relay --practice      # a Practice Game, e.g. to warm up (never counts)
```

- It records today's pair first (same as `record-daily`; commit `data/daily_pairs.jsonl` afterwards if it changed).
- Each turn it shows the Board by Side: Start Side, Target Side and floating words, with their Links and scores. After each Placement it shows that word's outcome and its score against every Board word. Type a word and press Enter. A blank line places nothing. Typos count: a Refused word still uses one of the 48 Placements.
- After each Placement it saves a screenshot of the game's own page (headless Chrome with your Player's cookie) to `screenshots/NN.png` and `screenshots/latest.png`. It waits 1 s for the board to settle first, and 6 s after the game ends so the chain finishes recoloring, then closes the win/loss dialog. Keep `latest.png` open in an image viewer that reloads on change. `--no-screenshots` turns this off. Screenshots need Google Chrome installed.
- The relay never shows clues, `update-semantics` or `validate-word` results (human-equal access, spec §1).
- Everything for one Game lives in one directory: `runs/daily/<gameId>/<player>/` (Daily) or `runs/practice/<player>/<timestamp>/` (Practice). It holds `jar.json` (the cookie: never delete it mid-game), `trace.jsonl`, `manifest.json` and `screenshots/`. `--player` names the Player (default `human`).

### Stopping and resuming

- Ctrl-D or Ctrl-C at the prompt leaves the Game mid-way. Nothing is lost: the Trace is written after every Placement.
- Run `uv run relay` again the same day to resume the Daily from its jar and Trace. A Practice Game resumes with `uv run relay --resume runs/practice/<player>/<timestamp>`.
- On resume, the Trace is replayed and checked against the game's page. If the game took a word that the Trace never recorded (a crash between the two), that word is recovered from the page. Its scores are then only its drawn Links, and the Trace gets a `recovered` incident.
- If the site errors or our Board disagrees with the game (`RulesMismatch`), the relay writes an `incident` line to the Trace, prints the Game directory and exits. Run it again to resume. If it fails again, stop and investigate: don't start a fresh cookie, because that would be a second attempt at the Daily.
- A finished Game (Trace has `game_end`) is refused: one attempt per Player per Daily.

## Browse and replay recorded Games

From the repo root, start the local viewer:

```bash
uv run browse-games
```

Open **http://127.0.0.1:8765**. Use `--port 8766` to choose another port or
`--runs /path/to/runs` to read another run directory. Stop the server with Ctrl-C.

- Search by Player or either word, or filter by Player type, game type, and result.
  Player types are Human and agent generators (a), (b), (c), and (J), as recorded
  in the Trace or run manifest. Missing metadata appears as **Unknown type**. Trial Agents,
  audits, and dry runs are labeled in the library.
- Select a Game to see its latest recorded Board. Use the slider, Placement
  buttons, or **Play** to replay it from the start. The Board shows Sides, floating
  words, the Chain, and Links evicted at the selected Placement as dashed lines.
- Inspect Pair Scores, the turn's Anchor Pair, Candidates, and the recorded
  selection reason. Expand **Recorded turn details** for Jev scores, usage, and
  other fields saved by that agent. Human games have no Candidate records.
- Use **Save SVG** or **Save PNG** to download the Board at the selected Placement.
- Click **Refresh** to discover new Games or reload a Trace still being written.
  An unfinished Trace does not imply its Player is currently running. Incidents
  and turns without a Placement appear at the end of its replay.
- **Compare** (`/compare`) shows one pair's Games side by side: pick the pair
  (game type and words; the pairs played most often come first), and every
  visible Game of it gets a column with its result, Placements, Chain, Board and
  placed words. The **Placement** slider steps every Board to the same Placement;
  a Game that finished sooner stays at its last one. **Open in viewer** opens that
  Game in the viewer. Dry runs are compared apart from the real Daily, and hidden
  Daily agent Games are counted, not shown.

The viewer reads local Traces only. It makes no game or model requests and changes
no run files. Daily agent results remain hidden, including through the API, until
that Daily's `human_done` marker exists. Use the existing `run-daily --human-done`
routine after the human plays. For browser play and the control panel, start
`harness` instead (next section): it serves this same viewer too.

## Control panel and browser play (`harness`)

From the repo root:

```bash
uv run harness
```

It serves four pages on **http://127.0.0.1:8765** (`--port` and `--runs` as for
`browse-games`): **Control** (`/control`), **Play** (`/play`), the **Viewer** (`/`) and
**Compare** (`/compare`).
Stop it with Ctrl-C. It refuses requests from other sites (any `Host` or
`Origin` but `127.0.0.1` or `localhost`) and any POST that isn't JSON.

**Control panel.** It shows today's Daily (UTC date): whether its pair is
recorded, the human's Game (not started, in progress, finished), how many agent
Players have finished, and whether results are shown (`human_done`). Like
`run-daily`, it shows only counts for the agents until the human is done.
Its buttons run the operator commands as subprocesses from the repo root and
show their output as it arrives:

| Button | Runs |
| --- | --- |
| Record the Daily pair | `record-daily` |
| Dry run | `run-daily --dry-run --budget 3` |
| Run the agents | `run-daily` |
| Mark human done | `run-daily --human-done` (also plays any agent that hasn't finished) |

The commands stay the source of truth: the panel adds nothing to them, and
everything in their sections of this runbook still applies. Only one command
runs at a time. Commit `data/daily_pairs.jsonl` afterwards, as with the CLI.
Each command's output also goes to `runs/harness-logs/<UTC timestamp>-<n>-<command>.log`.
Stopping the harness (Ctrl-C) doesn't stop a command it started: the command
carries on and its log keeps its output. The panel lists only commands started
since the harness started.

**Play.** The browser front end of the [CLI relay](#play-the-daily-on-the-cli-relay-human-player):
the same Environment, Game directory (`runs/daily/<gameId>/human/`, or
`runs/practice/human/<timestamp>/`), cookie jar, Trace and manifest. So the
same rules hold: one attempt per Daily, typos count, and a finished Daily is
refused.

- **Play today's Daily** records today's pair first, then starts the Game, or
  resumes it if the human left it mid-way (in the browser or on the relay).
- **New Practice Game** starts a fresh one. Unfinished Practice Games are listed
  under the buttons; click one to resume it.
- Type a word and press Enter. The page shows the Board (drawn from the Game's own
  Trace), the last Placement's outcome and its Pair Score against every Board word,
  the Placements used and left, and the Placements so far. No clue, no
  `update-semantics`, no agent Traces. **Save SVG** / **Save PNG** download the Board.
- **Leave** stops without ending the Game; start it again to resume. A site error or
  `RulesMismatch` adds an `incident` to the Trace and closes the Game, as on the
  relay; start it again to resume, and if it fails again, stop and investigate.
- Don't play the same Game on the relay and in the browser at once.
- There are no screenshots of the game's own page; use the relay for those.

## Run the agents on the Daily (`run-daily`)

The daily routine: record the pair after 00:00 UTC, the human plays on the relay, then `run-daily` plays every agent Player in `config/roster.toml` in parallel. The agents may also go first. Their results then stay hidden until you mark the day with `--human-done`, so the human plays blind.

```bash
uv run run-daily --dry-run --budget 3   # check the pipeline first: the Fake, real LLM calls (a few cents)
uv run run-daily                        # today's Daily, all agent Players
uv run run-daily --human-done           # after the human's game: show the agents' results
```

- Each Player's Game lives in `runs/daily/<gameId>/<player>/` (`jar.json`, `trace.jsonl`, `manifest.json`), next to the human's. A dry run goes to `runs/dry-run/<UTC date>/<player>/` and plays a Fake pair with no Pair Scores, so its games never Link: it checks the plumbing, not the play.
- Requests to linxicon.com share one rate across all Players (`rate` in the config, default 2.5/s), on top of each Player's own 1 s gap.
- **Hidden results:** without `--human-done`, the run prints only how many Players have finished. Don't open the agents' Traces before the human plays. `--human-done` writes `runs/daily/<gameId>/human_done`. From then on, every `run-daily` that day prints each Player's status and Placements.
- **Knowledge Bases:** a Player's `kb` in the config picks its condition: `none` (the default), `daily-learned`, `practice-frozen`, `practice-daily`, `ro:<path>` or `fork:<path>`. A Player with a KB keeps its own file, `runs/kb/<player>.jsonl`. `practice-frozen` reads its generator's Warm-up Checkpoint 25 read-only, and `practice-daily` starts its own file as a copy of it (see [Practice-train](#practice-train-run-train)). Until Checkpoint 25 exists, these Players wait: `run-daily` prints `waiting for Warm-up Checkpoint 25` and plays the others. They play from the first day it exists. Each completed Game is written to it (`record_game`), and a Daily on day d reads only Daily lines from before d. A dry run keeps its KBs in `runs/dry-run/<UTC date>/kb/`, never in `runs/kb/`. Never edit or delete a Roster KB file.
- **Ledger:** every OpenRouter and Jev call, including a dry run's, adds one line to `runs/ledger.jsonl` (`run`, `player`, tokens, `cost_usd`, `request_id`; Jev lines also have `board_word`). See [Reading the ledger](#reading-the-ledger).
- **Spend guard:** before each call, the run checks that the Roster's spend in the ledger (every line without `trial`), plus `reserve_usd` for each call in flight, stays within `cap_usd`. When it would not, each Player stops at its next call with a `spend cap` incident, and the run exits non-zero. To go on, raise the cap in the config (a deliberate decision), then run again.

### Incidents and resuming

- When a Player stops (site error, `RulesMismatch`, OpenRouter error, spend cap), its Trace gets an `incident` line, and the other Players carry on. The run prints which Players stopped and exits non-zero.
- Run `uv run run-daily` again the same day. Players whose Trace has `game_end` are skipped, and so are Players stopped by `CandidateExhausted` (no Candidate survived 10 batches). That stop is an outcome, not an incident: the Game is finished and unsolved (spec §7), it is written to the Player's KB, and it stays hidden until `--human-done`, which prints `stopped (CandidateExhausted)`. Resuming it would be a second attempt at the Daily. Unfinished ones resume from their jar and Trace, as with the relay. Never delete a Player's `jar.json` to start over: that would be a second attempt at the Daily.
- An OpenRouter error that says "reconcile billing before resume" means a call may have been charged without reaching the ledger. Check the OpenRouter activity page before you resume.

## Trial Agents (`run-trial`)

A Trial Agent is any agent configuration outside the Roster, used to tune λ, τ or prompts, or to reproduce a bug. Its Games never count in results, and it never writes to a Roster Player's Knowledge Base.

```bash
uv run run-trial --player trials/J-tau02.toml --games practice:5                       # fresh Practice Games, no KB
uv run run-trial --player trials/J-tau02.toml --games practice:5 --kb ro:runs/kb/J-daily.jsonl
uv run run-trial --player trials/J-tau02.toml --games practice:5 --kb fork:runs/kb/J-daily.jsonl@2026-11-20
```

- **The Trial Agent's TOML** holds the Player settings: `generator` (`a`, `b`, `c`, `J`, or `N` and `P`, which need the local scorer built first: see `docs/local-scorer.md`), and optionally `lam`, `tau`, `model`, `reasoning_effort`, `nudge`, `lessons_writer`, `lessons_writer_effort` and `name` (default: the file's stem). `model` is an OpenRouter model id that replaces the config's `model` for this Player. `reasoning_effort` (`low`, `medium` or `high`) turns reasoning on at that effort; without it reasoning is off, which some endpoints refuse (Sonnet 5.5: `Reasoning is mandatory`). With an effort set, each call's usage in the ledger and the Trace adds `reasoning_tokens`. `fork = "<Roster Player>"` starts from that Player's settings in `config/roster.toml`, and the file's own keys override them. The KB never comes from the TOML, only from `--kb`. Unknown keys are refused, so a misspelt `tua` can't pass unnoticed.

  ```toml
  # trials/J-tau02.toml: J-daily with a lower τ
  fork = "J-daily"
  tau = 0.2
  ```
- **`nudge = "generic-verbs"`** (opt-in; no Roster Player has it) adds a `tip` to the prompt's Board state on [Stuck turns](../CONTEXT.md) only: everyday verbs with many meanings (like set or take) can Link to many words. A nudged Player's `turn` events carry `nudge: true` or `false`, so analysis can split nudged turns from the rest; without the setting, prompts and Traces are unchanged. `trials/nudge-c.toml` and `trials/nudge-J.toml` fork `c-off` and `J-off` with it, and `trials/nudge-{c,J}-baseline.toml` are the same forks without it. Why, and the proposed comparison: [`generic-verb-probe.md`](generic-verb-probe.md).
- **Lessons** (trial-only; why and the planned comparison: [`lessons-trial.md`](lessons-trial.md)): `--lessons learn` starts an empty book of [Lessons](../CONTEXT.md). After each completed Game, one writer call edits the book, and `lessons.jsonl` in the run directory gains a line holding the whole book. `--lessons ro:<path>[@n]` plays with a `learn` run's book as it stood after Game n (default: its last), frozen. The writer is the Player's own model unless the TOML sets `lessons_writer` (and `lessons_writer_effort`). Writer calls go in the ledger as `call: "lessons"`, and every `turn` event lists the `lessons` in its prompt. `trials/lessons-*.toml` are the trial's arms. `run-daily` refuses Lessons settings.
- **`--games`:** `practice:N` plays N fresh random Practice Games, each on its own cookie. `set:<name>` plays every pair of a recorded [pair set](#pair-sets-record-pairs) in order, on the pair's own cookie; add `--repeat K` to play each pair K times in a row. `practice-train:i..j` plays pairs i to j of the Practice-train Set the same way. **Practice-eval is always refused** (it is the held-out yardstick), except under `--audit-eval` below.
- **`--kb`:**
  - `none` (default): no Knowledge Base.
  - `ro:<path>`: a read-only view of any KB file, such as a Warm-up Checkpoint or a Roster Player's `runs/kb/<player>.jsonl`. Nothing is written.
  - `fork:<path>`: a copy in the run directory (`kb.jsonl`), which the trial reads and writes after each completed Game. The source file is never touched.
  - `<path>@YYYY-MM-DD` takes the file as it stood after that day: later Daily lines are left out of the view or the copy.

  Every trial reads only Daily lines from before today, like the Roster on today's Daily, so a trial can't show today's results before `--human-done`. Trial code never opens a Roster KB file writable.
- **Forking a Roster agent** = `fork = "<player>"` in the TOML plus `--kb fork:runs/kb/<player>.jsonl` (or `ro:` to only read it). The manifest records `forked_from`.
- **Output:** each run gets its own directory `runs/trials/<name>/<UTC timestamp>/`: `manifest.json` (the settings, `kb`, `games`, `budget`, commit, and for (J) `calibration_sha256`), `kb.jsonl` for a fork, `lessons.jsonl` for `--lessons learn`, and one directory per Game (`01/`, `02/`, …, each with `trace.jsonl`, and `jar.json` unless the Game plays on a pair set's cookie). The manifest, every Trace's `game_start` and every ledger line carry `trial: true`, so analysis can leave them out.
- `--budget N` lowers the Placement Budget (default 48), e.g. for a cheap check.
- **Trial spend cap:** trials and audits share one cap, `trial_cap_usd` in `config/roster.toml` ($5; a config without it is refused), counted over the ledger's `trial` lines only. Roster spend doesn't count toward it, and trial spend doesn't count toward the Roster's `cap_usd`. When the cap would be passed, the run stops with a `spend cap` incident and exits non-zero.
- **Stops:** a trial stops at the first Game that fails (site error, `RulesMismatch`, OpenRouter or Jev error, spend cap), prints that Game's directory and exits non-zero. Trials don't resume: start a new run. The failed Game wrote nothing to the KB.

### Pair sets (`record-pairs`)

A pair set is a fixed list of Practice pairs that several Players, or one Player several times, can play. Linxicon replays a Practice pair only on the cookie that holds it (same-cookie retry), so each pair keeps its own cookie.

```bash
uv run record-pairs --set pilot-repeat --n 3                                         # places nothing
uv run run-trial --player trials/pilot-a.toml --games set:pilot-repeat --repeat 5   # each pair 5 times
```

- The set lives in `runs/pairs/<name>/`: `pairs.jsonl` (`n`, `tl`, `br`, `recorded_at`) and one directory per pair (`01/`, …) with its `jar.json`. Never delete a pair's jar: the pair is gone with it.
- A set is fixed once recorded: recording the same name again is refused. A recording that fails leaves no set.
- Sets are disjoint: a drawn pair that is already in a recorded set, earlier in the same set, or in any trial's Trace under `runs/trials/` (the Pilot's fresh pairs), either way round, is redrawn on a fresh cookie, up to 5 times per pair.
- Each replay retries the cookie's latest round, and the run stops if that round is not the recorded pair. A Game's Trace tags `pair_set`, `pair_n` and `rep` on `game_start`.
- Two runs can't play the same pair at once. A Game holds its pair's lock, and another run waits for it (it prints `waiting for pair NN`), so two Players started on one set together take turns, Game by Game.
- A set's name is lowercase letters, digits and dashes. `set:practice-eval` is refused like any Practice-eval play, and `set:practice-train` points to `practice-train:i..j`.

### Practice-train (`run-train`)

The Practice-train Set (100 pairs) builds the Practice-KB Players' Knowledge Bases before they play Dailies. Record it and the Practice-eval Set (20 pairs) once, then train in stages:

```bash
uv run record-pairs --set practice-train --n 100
uv run record-pairs --set practice-eval --n 20     # disjoint from Practice-train
uv run run-train --to 25                           # (c) and (J) play pairs 1..25: Checkpoints 5, 10, 20, 25
uv run run-train --to 100                          # later (S9): continues from pair 26
```

- There is one trainer per generator, `train-c` and `train-J`. Each plays with the settings of its Roster Practice-KB Players (`kb = "practice-frozen"` or `"practice-daily"`); if those Players' settings differ, the run is refused. `--generators c` (or `J`) trains one of them.
- Each trainer lives in `runs/practice-train/<c|J>/`: `manifest.json`, `kb.jsonl` (its Knowledge Base, written after each completed Game), one directory per pair (`001/trace.jsonl`, …) and `checkpoints/<n>.jsonl`. **Warm-up Checkpoint n** is a frozen copy of `kb.jsonl` after Game n, for n in 5, 10, 20, 25, 50, 75, 100. It is taken once and never overwritten. Never edit or delete a Checkpoint or a trainer's `kb.jsonl`.
- The pairs play in order, each on the pair's own cookie under its lock, so (c) and (J) take turns on each pair. Requests share the config's `rate`. Don't run `run-train` while `run-daily` runs: the two processes don't share a rate limit.
- **Spend** counts against the Roster's `cap_usd` (the evaluation budget), not the trial cap. Ledger lines have `run: practice-train` and `player: train-c` or `train-J`.
- **Stopped Games:** a Game stopped by `CandidateExhausted` (no Candidate survived 10 batches) counts as played and unsolved, as in the report (spec §7). The trainer prints `pair N stopped (CandidateExhausted): unsolved`, writes the Game to its KB and goes on to the next pair. It is never played again.
- **Stops and resuming:** for anything else (site error, `RulesMismatch`, OpenRouter or Jev error, spend cap), a trainer stops at that Game and the run exits non-zero; the other trainer goes on. Run the same command again to continue from the first unfinished pair. An unfinished Game is played again from a fresh retry of its pair. Its old Trace is kept as `trace.stopped-<k>.jsonl` and it wrote nothing to the KB.

### Practice-eval (`run-eval`)

The Practice-eval Set (20 pairs) is the held-out yardstick: the KB-off ladder and every Warm-up Checkpoint play it, so the report can draw the generator ladder and the warm-up curve on the same pairs.

```bash
uv run run-eval                       # every Practice-eval Player whose Checkpoint exists
uv run run-eval --players a,b,c-cp25  # only these
```

- **Players (18):** the KB-off ladder `a`, `b`, `c-off`, `J-off` with their Roster settings, and one **Checkpoint Player** per Warm-up Checkpoint and generator, `c-cp5` … `c-cp100` and `J-cp5` … `J-cp100`. A Checkpoint Player plays with its trainer's settings (`run-train`'s) and a read-only view of `runs/practice-train/<g>/checkpoints/<n>.jsonl`, so it learns nothing as it plays.
- A Checkpoint Player whose Checkpoint doesn't exist yet prints `waiting for Warm-up Checkpoint n` and is skipped; run again once `run-train` has frozen it. The Checkpoint 5–25 Players and the ladder can play before training reaches 100.
- Each Player lives in `runs/practice-eval/<player>/`: `manifest.json` (settings, `kb = "none"` or `"checkpoint:<n>"`) and one directory per pair (`01/trace.jsonl`, …). All Players play the pairs in order, each on the pair's cookie under its lock, so they take turns on each pair (`waiting for pair NN` is normal).
- **Spend** counts against the Roster's `cap_usd`. Ledger lines have `run: practice-eval` and the Player's name. Don't run `run-eval` while `run-daily` or `run-train` runs: the processes don't share a rate limit.
- **Stops and resuming** work as in `run-train`: a Game stopped by `CandidateExhausted` is played and unsolved, never replayed; any other stop leaves that Player's Game unfinished, the run exits non-zero, and running again replays it from a fresh retry (old Trace kept as `trace.stopped-<k>.jsonl`).
- **Closing:** when every Player has finished every pair, the run writes `runs/practice-eval/closed` (time, Players, pair count) and prints `the Practice-eval Set is closed`. From then on `run-eval` refuses to play, and `run-trial --audit-eval` may. Until then each run prints which Players are unfinished. Never write or delete the marker by hand.

### Audits

Two flags let a trial touch what is otherwise off limits, for bug reproduction or overfitting checks. Both need `--purpose "<why>"`. An audit run is tagged `audit: true` (manifest and Traces; analysis leaves it out by default) and adds a row to the **audit register** `runs/audits.md` (date, run directory, flag, settings and KB, purpose) before it plays. The report lists every audit.

```bash
uv run run-trial --player trials/J-tau02.toml --allow-daily --purpose "reproduce J-daily's RulesMismatch" --kb ro:runs/kb/J-daily.jsonl
```

- `--allow-daily` plays today's Daily (instead of `--games`) on the trial's own fresh cookie, **only after every Roster Player in `config/roster.toml` has finished it and `--human-done` has been set**; otherwise it is refused.
- `--audit-eval` lets a trial play Practice-eval pairs (`--games practice-eval:i..j` or `set:practice-eval [--repeat K]`), on the Set's own cookies, but **only once the Practice-eval Set is closed** (`runs/practice-eval/closed`, written by `run-eval`). Before that it is refused, and with `--audit-eval` any other `--games` is refused.

### Calibration refit (`refit-calibration`)

```bash
uv run refit-calibration    # writes data/calibration/<model>.placed.json; no calls
```

Refits Jev's isotonic calibration map on the words Roster (J) Games placed outside Practice-eval, and records `tau_matched`: the τ at which as many first batches clear it as clear 0.25 with the shipped map. A (J) Trial Agent plays with it through the opt-in `calibration` setting (a map path), and usually with `tau` set to `tau_matched` (`trials/refit-J.toml`). Results: `docs/calibration-refit.md`.

## Reading the ledger

`runs/ledger.jsonl` has one line per OpenRouter call (LLM or Jev), from every command: `at`, `run`, `player`, tokens, `cost_usd`, `request_id`, and `trial: true` on trial and audit lines.

```bash
jq -s 'map(select(.trial | not) | .cost_usd) | add' runs/ledger.jsonl   # Roster spend (cap_usd)
jq -s 'map(select(.trial) | .cost_usd) | add' runs/ledger.jsonl         # trial spend (trial_cap_usd)
jq -s 'group_by(.run) | map({run: .[0].run, usd: (map(.cost_usd) | add)})' runs/ledger.jsonl   # by run
```

## Report tables (`report`)

Builds the report's 9 artifacts (spec §7) from the Traces. It only reads `runs/` and calls no API, so it is safe at any time, including mid-window on partial data.

```bash
uv run report                                  # writes runs/report/report.md, a CSV per table and figure, the figures
uv run report --out /tmp/report --include-trials
uv run report --boards 0                       # no failure-case Board renders (they need Google Chrome)
```

- Tables: 1 generator ladder (Daily and Practice-eval, with paired rungs and each agent vs the human), 2 KB grid (Daily), 3 (c) vs (J) matched, 4 KB effect by hint kind, 5 cost and latency. The last section lists every audit run and the audit register.
- Figures, each as PNG and SVG with its CSV as the table view: 6 learning curves (`6-warmup-curve`: Practice-eval by Warm-up Checkpoint, 0 = KB off; `6-daily-curve`: each KB Player's running mean over the Dailies, with the human), 7 failure cases (`7-failure-cases.csv` and `boards/`: up to `--boards` unsolved Roster agent Games, default 6, one of each way to fail in turn, each Board as it ended, drawn by the viewer's `renderBoard` in headless Chrome), 8 calibration (`8-calibration`: (c)'s self-reported and (J)'s Jev forecasts that the placed word Links to an Anchor word, binned, against how often it did).
- 9 repeat check (`9-repeat-check`, `9-repeat-check-split`): the Pilot's within-pair variance. For each trial Player that replayed a Pair Set with `--repeat`, its fullest complete run (every Game it started was scored; the latest on a tie; audit runs never count), with Placements per rep and the share of the spread that is the model's sampling rather than pair difficulty. Always given, with or without `--include-trials`.
- Counted: Games that ended (`game_end`, or stopped by `CandidateExhausted`, which counts as unsolved at 48). Games cut short by an infrastructure incident, dry runs, and Daily agent Games without that Daily's `human_done` are left out. Trial and audit Games are left out unless `--include-trials`.
- Paired tests use the Dailies or pairs both Players played: exact McNemar on solves (Newcombe's 95% CI on the difference), exact Wilcoxon signed-rank on Placements (unsolved at the Budget; 95% t-interval on the mean difference).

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
