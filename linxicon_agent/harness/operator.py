"""The harness's operator side: the control panel's commands and status, and browser play.

The control panel only calls the operator commands (`record-daily`, `run-daily`)
as subprocesses and shows their output; the commands stay the source of truth.
Browser play is the CLI relay's Game with a different front end: the same
Environment, Game directory, Trace and resume rules (`relay.open_game`, `relay.begin`).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from linxicon_agent.adapter.client import LinxiconClient, LinxiconError
from linxicon_agent.env.environment import (
    Environment,
    Game,
    GameOver,
    LinxiconEnvironment,
    Observation,
    RulesMismatch,
)
from linxicon_agent.runner import record_daily, relay
from linxicon_agent.trace.trace import TraceWriter, read_trace, stopped

PLAYER = "human"
OUTPUT_LIMIT = 200_000  # the last characters of a command's log the panel shows


class OperatorError(Exception):
    """A request the operator side refuses; the message is shown as is."""


def commands(runs: Path, record_file: Path) -> dict[str, list[str]]:
    """The control panel's commands, by name: each is an operator command line, run as is."""
    python = [sys.executable, "-m"]
    run_daily = [*python, "linxicon_agent.runner.run_daily", "--runs", str(runs)]
    return {
        "record-daily": [*python, "linxicon_agent.runner.record_daily", "--record-file", str(record_file)],
        "run-daily-dry": [*run_daily, "--dry-run", "--budget", "3"],
        "run-daily": run_daily,
        "human-done": [*run_daily, "--human-done"],
    }


class Jobs:
    """Runs one command at a time; each run's output goes to its own log file in `log_dir`.

    A command runs in its own session, so stopping the harness (Ctrl-C) doesn't
    stop it: it carries on, and its log keeps its output.
    """

    def __init__(self, commands: Mapping[str, Sequence[str]], log_dir: Path, *, cwd: Path | None = None) -> None:
        self.commands = commands
        self.log_dir = log_dir
        self.cwd = cwd
        self.lock = threading.Lock()
        self.jobs: list[dict[str, Any]] = []

    def start(self, name: str) -> dict[str, Any]:
        if name not in self.commands:
            raise OperatorError(f"unknown command {name!r}")
        with self.lock:
            if any(job["exit_code"] is None for job in self.jobs):
                raise OperatorError("another command is still running; wait for it to finish")
            argv = list(self.commands[name])
            self.log_dir.mkdir(parents=True, exist_ok=True)
            log = self.log_dir / f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{len(self.jobs) + 1}-{name}.log"
            with log.open("w") as out:
                process = subprocess.Popen(argv, cwd=self.cwd, stdout=out, stderr=subprocess.STDOUT,
                                           stdin=subprocess.DEVNULL, start_new_session=True,
                                           env={**os.environ, "PYTHONUNBUFFERED": "1"})
            job = {"id": len(self.jobs) + 1, "name": name, "argv": argv, "log": str(log), "exit_code": None,
                   "started_at": _now()}
            self.jobs.append(job)
        threading.Thread(target=self._wait, args=(job, process), daemon=True).start()
        return self.view(job)

    def _wait(self, job: dict[str, Any], process: subprocess.Popen[bytes]) -> None:
        code = process.wait()
        with self.lock:
            job["exit_code"], job["ended_at"] = code, _now()

    def list(self) -> list[dict[str, Any]]:
        with self.lock:
            return [self.view(job) for job in reversed(self.jobs)]

    def view(self, job: dict[str, Any]) -> dict[str, Any]:
        try:
            output = Path(job["log"]).read_text(errors="replace")[-OUTPUT_LIMIT:]
        except OSError:
            output = ""
        return {**job, "output": output, "running": job["exit_code"] is None}


def daily_status(runs: Path, record_file: Path, today: date | None = None) -> dict[str, Any]:
    """Today's Daily as the control panel shows it: whether its pair is recorded, the human's
    Game, how many agents have finished (counts only, like `run-daily`) and the `human_done` mark."""
    today = today or datetime.now(UTC).date()
    pair = None
    if record_file.exists():
        for line in record_file.read_text().splitlines():
            if line.strip() and (entry := json.loads(line))["date"] == today.isoformat():
                pair = entry
    status: dict[str, Any] = {"date": today.isoformat(), "pair": pair}
    if pair is None:
        return status
    day_dir = runs / "daily" / str(pair["game_id"])
    human = day_dir / PLAYER / "trace.jsonl"
    status["human"] = _game_state(human) if human.exists() else None
    agents = [d for d in day_dir.iterdir() if d.is_dir() and d.name != PLAYER] if day_dir.is_dir() else []
    status["agents"] = len(agents)
    status["agents_finished"] = sum(_game_state(d / "trace.jsonl")["finished"] for d in agents
                                    if (d / "trace.jsonl").exists())
    status["human_done"] = (day_dir / "human_done").exists()
    return status


def _game_state(trace_path: Path) -> dict[str, Any]:
    events = read_trace(trace_path)
    end = next((e for e in events if e["event"] == "game_end"), None)
    return {"finished": end is not None or stopped(events), "status": end["status"] if end else "in_progress",
            "placements": sum(e["event"] == "placement" for e in events)}


def _connect(game_dir: Path, game: Game, stack: ExitStack) -> Environment:
    client = stack.enter_context(LinxiconClient(game_dir / "jar.json"))
    return LinxiconEnvironment(client)


class PlaySession:
    """The human's one Game in progress in the browser, at most one at a time.

    A Daily goes in `runs/daily/<gameId>/human/`, a Practice Game in
    `runs/practice/human/<timestamp>/`, as with the relay, so either front end
    can resume what the other left. Like the relay, a Game that hits a site
    error gets an `incident` line and is closed; starting it again resumes it.
    """

    def __init__(self, runs: Path, *, connect: Callable[[Path, Game, ExitStack], Environment] = _connect,
                 todays_daily: Callable[[Path, str], tuple[Any, Path]] = relay.todays_daily) -> None:
        self.runs = runs
        self.connect = connect
        self.todays_daily = todays_daily
        self.lock = threading.Lock()
        self.stack: ExitStack | None = None
        self.env: Environment | None = None
        self.trace: TraceWriter | None = None
        self.game_dir: Path | None = None
        self.obs: Observation | None = None

    def start(self, kind: str, resume: str | None = None) -> dict[str, Any]:
        with self.lock:
            if self.stack is not None:
                raise OperatorError("a Game is already in progress; leave it first")
            if kind == "daily":
                game = Game("daily")
                try:
                    _, game_dir = self.todays_daily(self.runs, PLAYER)
                except (record_daily.RecordError, httpx.HTTPError) as e:
                    raise OperatorError(f"could not read today's Daily: {e}") from None
            elif kind == "practice":
                game = Game("practice")
                game_dir = self._practice_dir(resume)
            else:
                raise OperatorError(f"unknown game type {kind!r}")
            try:
                history = relay.open_game(game_dir, player=PLAYER, game=game, resuming=resume is not None)
            except (relay.Finished, FileNotFoundError) as e:
                raise OperatorError(str(e)) from None
            stack = ExitStack()
            trace = stack.enter_context(TraceWriter(game_dir / "trace.jsonl", player=PLAYER, game=game))
            try:
                env = self.connect(game_dir, game, stack)
                obs = relay.begin(env, game, trace, lambda _: None, history=history)
            except (LinxiconError, RulesMismatch, httpx.HTTPError) as e:
                trace.incident(type(e).__name__, message=str(e))
                stack.close()
                raise OperatorError(f"{e}. The Game is saved in {game_dir}; start it again to resume.") from None
            except BaseException:
                stack.close()
                raise
            self.stack, self.env, self.trace, self.game_dir, self.obs = stack, env, trace, game_dir, obs
            return self._view()

    def _practice_dir(self, resume: str | None) -> Path:
        root = (self.runs / "practice" / PLAYER).resolve()
        if resume is None:
            return root / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        game_dir = (self.runs / resume).resolve()
        if game_dir.parent != root:
            raise OperatorError("only the human's own Practice Games can be resumed")
        return game_dir

    def place(self, word: str) -> dict[str, Any]:
        with self.lock:
            if self.env is None or self.trace is None or self.obs is None:
                raise OperatorError("no Game in progress")
            if not word.strip():
                return self._view()
            try:
                r = self.env.place(word)
            except GameOver:
                return self._end()
            except (LinxiconError, RulesMismatch, httpx.HTTPError) as e:
                self.trace.incident(type(e).__name__, message=str(e))
                game_dir = self.game_dir
                self._close()
                raise OperatorError(f"{e}. The Game is saved in {game_dir}; start it again to resume.") from None
            self.trace.placement(r)
            self.obs = r.observation
            if self.obs.status != "in_progress":
                return self._end()
            return self._view()

    def _end(self) -> dict[str, Any]:
        assert self.trace is not None and self.obs is not None
        self.trace.game_end(self.obs)
        view = self._view()
        self._close()
        return view

    def leave(self) -> dict[str, Any]:
        """Stop playing without ending the Game: it has no `game_end`, so it can be resumed."""
        with self.lock:
            self._close()
            return {"playing": False}

    def state(self) -> dict[str, Any]:
        with self.lock:
            return self._view() if self.stack else {"playing": False}

    def _close(self) -> None:
        if self.stack:
            self.stack.close()
        self.stack = self.env = self.trace = self.game_dir = self.obs = None

    def _view(self) -> dict[str, Any]:
        assert self.game_dir is not None and self.obs is not None
        trace_id = (self.game_dir / "trace.jsonl").resolve().relative_to(self.runs.resolve()).as_posix()
        return {"playing": self.obs.status == "in_progress", "trace": trace_id, "status": self.obs.status}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
