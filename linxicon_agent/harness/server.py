"""Local HTML harness: the Trace viewer and compare, and with `harness` also the control panel and play.

`uv run browse-games` serves the read-only viewer. `uv run harness` adds the
control panel (operator commands) and browser play (see `operator.py`).
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from linxicon_agent.env.rules import find_chain
from linxicon_agent.harness.operator import (
    Jobs,
    OperatorError,
    PlaySession,
    commands,
    daily_status,
)
from linxicon_agent.trace.trace import board_at

STATIC = Path(__file__).with_name("static")
MIME = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
VIEWER_FILES = {"/": "index.html", "/app.js": "app.js", "/board.js": "board.js", "/style.css": "style.css",
                "/compare": "compare.html", "/compare.js": "compare.js"}
OPERATOR_FILES = {"/control": "control.html", "/control.js": "control.js", "/play": "play.html", "/play.js": "play.js"}


class Operator:
    """What `harness` adds to the viewer: the control panel's commands and status, and browser play."""

    def __init__(self, runs: Path, *, record_file: Path = Path("data/daily_pairs.jsonl"),
                 jobs: Jobs | None = None, play: PlaySession | None = None) -> None:
        self.runs, self.record_file = runs, record_file
        self.jobs = jobs or Jobs(commands(runs, record_file), runs / "harness-logs")
        self.play = play or PlaySession(runs)

    def post(self, path: str, body: dict[str, Any]) -> Any:
        if path == "/api/commands":
            return self.jobs.start(str(body.get("name", "")))
        if path == "/api/play/start":
            resume = body.get("resume")
            return self.play.start(str(body.get("type", "")), str(resume) if resume is not None else None)
        if path == "/api/play/place":
            return self.play.place(str(body.get("word", "")))
        if path == "/api/play/leave":
            return self.play.leave()
        raise FileNotFoundError(path)

    def get(self, path: str) -> Any:
        if path == "/api/status":
            return {"daily": daily_status(self.runs, self.record_file), "jobs": self.jobs.list()}
        if path == "/api/play":
            return self.play.state()
        raise FileNotFoundError(path)


class TraceStore:
    def __init__(self, runs: Path) -> None:
        self.runs = runs.resolve()

    def read(self, trace_id: str) -> list[dict[str, Any]]:
        events, path = self._parse(trace_id)
        start = next(e for e in events if e["event"] == "game_start")
        relative = path.relative_to(self.runs)
        if start["game"]["type"] == "daily" and relative.parts[0] != "dry-run":
            human = start["player"] == "human" and path.parent.name == "human"
            marked = (relative.parts[0] == "daily" and len(relative.parts) == 4
                      and (path.parent.parent / "human_done").is_file())
            if not human and not marked:
                raise PermissionError("Daily agent results are hidden until --human-done")
        return events

    def _parse(self, trace_id: str) -> tuple[list[dict[str, Any]], Path]:
        """A Trace's events before the Daily visibility check: outside `read`, use only the pair."""
        path = (self.runs / trace_id).resolve()
        if not path.is_relative_to(self.runs) or path.name != "trace.jsonl":
            raise FileNotFoundError("Trace not found")
        # A writer may be partway through its final JSONL line. Only that line
        # can be ignored; corruption in a committed line must stay visible.
        lines = path.read_text().splitlines(keepends=True)
        events = []
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                if i == len(lines) - 1 and not line.endswith("\n"):
                    break
                raise ValueError("Trace contains an invalid JSON line") from None
            if not isinstance(event, dict) or "event" not in event:
                raise ValueError("Trace contains an invalid event")
            events.append(event)
        if not any(e["event"] == "game_start" for e in events):
            raise ValueError("Trace has no game_start yet")
        return events, path

    def list_games(self) -> dict[str, Any]:
        games, hidden, unreadable = [], 0, 0
        for path in self.runs.rglob("trace.jsonl"):
            trace_id = path.relative_to(self.runs).as_posix()
            try:
                events = self.read(trace_id)
                games.append(summary(trace_id, events, self.player_type(trace_id, events)))
            except PermissionError:
                hidden += 1
            except (OSError, ValueError, KeyError, TypeError):
                unreadable += 1
        games.sort(key=lambda g: (g["started_at"], g["id"]), reverse=True)
        return {"games": games, "hidden": hidden, "unreadable": unreadable}

    def compare(self, game_type: str, tl: str, br: str) -> dict[str, Any]:
        """Every visible Game of one pair (game type or dry run, start and target words), replayed side by side."""
        games, hidden = [], 0
        for path in self.runs.rglob("trace.jsonl"):
            trace_id = path.relative_to(self.runs).as_posix()
            try:
                events, _ = self._parse(trace_id)
                start = next(e for e in events if e["event"] == "game_start")
                # Dry runs are their own game type, as in the viewer's filter.
                kind = "dry-run" if trace_id.startswith("dry-run/") else start["game"]["type"]
                if (kind, start["tl"], start["br"]) != (game_type, tl, br):
                    continue
                games.append(self.replay(trace_id))
            except PermissionError:
                hidden += 1
            except (OSError, ValueError, KeyError, TypeError):
                continue
        games.sort(key=lambda g: (g["game"]["started_at"], g["game"]["id"]))
        return {"type": game_type, "tl": tl, "br": br, "games": games, "hidden": hidden}

    def player_type(self, trace_id: str, events: list[dict[str, Any]]) -> str:
        start = next(e for e in events if e["event"] == "game_start")
        for event in events:
            if event.get("generator") in ("a", "b", "c", "J"):
                return event["generator"]
        # A new or interrupted agent may have no turn yet. Daily and relay
        # manifests sit beside the Trace; trial manifests sit one level above.
        directory = (self.runs / trace_id).resolve().parent
        for parent in (directory, directory.parent):
            path = (parent / "manifest.json").resolve()
            if not path.is_relative_to(self.runs):
                continue
            try:
                manifest = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if not isinstance(manifest, dict) or manifest.get("player") != start["player"]:
                continue
            if manifest.get("generator") in ("a", "b", "c", "J"):
                return manifest["generator"]
            if manifest.get("relay") is True:
                return "human"
        return "human" if start["player"] == "human" else "unknown"

    def replay(self, trace_id: str) -> dict[str, Any]:
        events = self.read(trace_id)
        start = next(e for e in events if e["event"] == "game_start")
        end = next((e for e in reversed(events) if e["event"] == "game_end"), None)
        frames = []
        turns: list[dict[str, Any]] = []
        incidents: list[dict[str, Any]] = []
        for event in events:
            kind = event["event"]
            if kind == "turn":
                turns.append(event)
            elif kind == "incident":
                incidents.append(event)
            elif kind in ("game_start", "placement"):
                n = event.get("n", 0)
                board, links = board_at(events, n)
                chain = find_chain(list(links), start["tl"], start["br"])
                frames.append({
                    "n": n, "board": board, "links": [asdict(x) for x in links],
                    "chain": chain, "status": event.get("status", "in_progress"),
                    "left": max(0, start["budget"] - n),
                    "placement": event if kind == "placement" else None,
                    "turns": turns, "incidents": incidents,
                })
                turns, incidents = [], []
        # Retain failed or interrupted turns which have no Placement yet.
        if end:
            frames[-1]["status"] = end["status"]
            frames[-1]["chain"] = end.get("chain")
        return {"game": summary(trace_id, events, self.player_type(trace_id, events)), "frames": frames,
                "pending_turns": turns, "incidents": incidents}


def summary(trace_id: str, events: list[dict[str, Any]], player_type: str) -> dict[str, Any]:
    start = next(e for e in events if e["event"] == "game_start")
    placed = [e for e in events if e["event"] == "placement"]
    end = next((e for e in reversed(events) if e["event"] == "game_end"), None)
    return {
        "id": trace_id, "player": start["player"], "player_type": player_type, "type": start["game"]["type"],
        "tl": start["tl"], "br": start["br"], "started_at": start["at"],
        "trial": start.get("trial", False), "audit": start.get("audit", False),
        "dry_run": trace_id.startswith("dry-run/"), "budget": start["budget"],
        "placements": placed[-1]["n"] if placed else 0,
        "status": end["status"] if end else placed[-1]["status"] if placed else "in_progress",
        "complete": end is not None,
        "incidents": sum(e["event"] == "incident" for e in events),
    }


def make_server(runs: Path, port: int = 8765, *, operator: Operator | None = None) -> ThreadingHTTPServer:
    store = TraceStore(runs)
    files = VIEWER_FILES | (OPERATOR_FILES if operator else {})

    class Handler(BaseHTTPRequestHandler):
        def local(self) -> bool:
            """Refuse other sites' pages: a rebound DNS name (Host) or a cross-site request (Origin)."""
            port = self.server.server_address[1]
            hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
            origin = self.headers.get("Origin")
            if self.headers.get("Host") in hosts and (origin is None or origin.removeprefix("http://") in hosts):
                return True
            self.send_json({"error": "Forbidden"}, 403)
            return False

        def do_GET(self) -> None:
            if not self.local():
                return
            url = urlsplit(self.path)
            try:
                if url.path == "/api/games":
                    self.send_json(store.list_games() | {"operator": operator is not None})
                elif url.path == "/api/replay":
                    trace_id = parse_qs(url.query).get("id", [""])[0]
                    self.send_json(store.replay(trace_id))
                elif url.path == "/api/compare":
                    query = parse_qs(url.query)
                    pair = (query.get(key, [""])[0] for key in ("type", "tl", "br"))
                    self.send_json(store.compare(*pair))
                elif operator and url.path in ("/api/status", "/api/play"):
                    self.send_json(operator.get(url.path))
                elif url.path in files:
                    name = files[url.path]
                    self.send_data((STATIC / name).read_bytes(), MIME[Path(name).suffix] + "; charset=utf-8")
                else:
                    self.send_json({"error": "Not found"}, 404)
            except FileNotFoundError:
                self.send_json({"error": "Trace not found"}, 404)
            except PermissionError:
                self.send_json({"error": "Daily agent results are hidden until --human-done"}, 403)
            except (ValueError, KeyError, TypeError, OSError):
                self.send_json({"error": "Cannot read this Trace. It may be incomplete or malformed."}, 422)

        def do_POST(self) -> None:
            if not operator:
                self.send_json({"error": "Not supported"}, 501)
                return
            if not self.local():
                return
            # JSON only: a cross-site form can't send it without a CORS preflight, which is never granted.
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                self.send_json({"error": "Expected application/json"}, 415)
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not isinstance(body, dict):
                    raise TypeError("expected a JSON object")
                self.send_json(operator.post(urlsplit(self.path).path, body))
            except FileNotFoundError:
                self.send_json({"error": "Not found"}, 404)
            except OperatorError as e:
                self.send_json({"error": str(e)}, 409)
            except (ValueError, TypeError):
                self.send_json({"error": "Invalid request body"}, 400)

        def send_json(self, data: Any, status: int = 200) -> None:
            self.send_data(json.dumps(data).encode(), "application/json", status)

        def send_data(self, body: bytes, mime: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; "
                             "style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv: list[str] | None = None, *, operator: bool = False) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    with make_server(args.runs, args.port, operator=Operator(args.runs) if operator else None) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        if operator:
            print(f"Linxicon harness: {url}/control (control panel), {url}/play, {url}/ (viewer). Ctrl-C to stop",
                  flush=True)
        else:
            print(f"Linxicon viewer: {url} (Ctrl-C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def harness(argv: list[str] | None = None) -> int:
    return main(argv, operator=True)


if __name__ == "__main__":
    raise SystemExit(main())
