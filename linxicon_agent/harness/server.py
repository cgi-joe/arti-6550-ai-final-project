"""Read-only local Trace browser. Run with `uv run browse-games`."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from linxicon_agent.env.rules import find_chain
from linxicon_agent.trace.trace import board_at

STATIC = Path(__file__).with_name("static")


class TraceStore:
    def __init__(self, runs: Path) -> None:
        self.runs = runs.resolve()

    def read(self, trace_id: str) -> list[dict[str, Any]]:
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
        start = next((e for e in events if e["event"] == "game_start"), None)
        if start is None:
            raise ValueError("Trace has no game_start yet")
        relative = path.relative_to(self.runs)
        if start["game"]["type"] == "daily" and relative.parts[0] != "dry-run":
            human = start["player"] == "human" and path.parent.name == "human"
            marked = (relative.parts[0] == "daily" and len(relative.parts) == 4
                      and (path.parent.parent / "human_done").is_file())
            if not human and not marked:
                raise PermissionError("Daily agent results are hidden until --human-done")
        return events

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


def make_server(runs: Path, port: int = 8765) -> ThreadingHTTPServer:
    store = TraceStore(runs)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = urlsplit(self.path)
            try:
                if url.path == "/api/games":
                    self.send_json(store.list_games())
                elif url.path == "/api/replay":
                    trace_id = parse_qs(url.query).get("id", [""])[0]
                    self.send_json(store.replay(trace_id))
                elif url.path in ("/", "/app.js", "/style.css"):
                    name = "index.html" if url.path == "/" else url.path[1:]
                    mime = {"index.html": "text/html", "app.js": "text/javascript", "style.css": "text/css"}
                    self.send_data((STATIC / name).read_bytes(), mime[name] + "; charset=utf-8")
                else:
                    self.send_json({"error": "Not found"}, 404)
            except FileNotFoundError:
                self.send_json({"error": "Trace not found"}, 404)
            except PermissionError:
                self.send_json({"error": "Daily agent results are hidden until --human-done"}, 403)
            except (ValueError, KeyError, TypeError, OSError):
                self.send_json({"error": "Cannot read this Trace. It may be incomplete or malformed."}, 422)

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    with make_server(args.runs, args.port) as server:
        print(f"Linxicon viewer: http://127.0.0.1:{server.server_port} (Ctrl-C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
