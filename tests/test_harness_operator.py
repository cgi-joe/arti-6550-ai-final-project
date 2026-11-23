"""The harness's control panel and browser play: commands run as is, play writes the relay's Trace."""

import json
import shutil
import sys
import threading
import time
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

from linxicon_agent.adapter.client import LinxiconError
from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.harness.operator import (
    Jobs,
    OperatorError,
    PlaySession,
    daily_status,
)
from linxicon_agent.harness.server import Operator, make_server
from linxicon_agent.trace.trace import TraceWriter, read_trace

SCORES = {("note", "twenty"): 0.6, ("note", "writing"): 0.3235520246102299,
          ("write", "writing"): 0.7657854989291563, ("note", "write"): 0.4400633080777432}


def fake_connect(game_dir, game, stack):
    return FakeEnvironment("twenty", "writing", SCORES)


def session(runs, connect=fake_connect):
    return PlaySession(runs, connect=connect, todays_daily=lambda runs, player: (None, runs / "daily/1011" / player))


def wait(jobs):
    for _ in range(200):
        if not any(job["running"] for job in jobs.list()):
            return jobs.list()
        time.sleep(0.02)
    raise AssertionError("command still running")


def test_commands_run_one_at_a_time_and_keep_their_output(tmp_path):
    jobs = Jobs({"hello": [sys.executable, "-c", "print('hello'); raise SystemExit(3)"],
                 "slow": [sys.executable, "-c", "import time; time.sleep(0.3)"]}, tmp_path / "logs", cwd=tmp_path)
    with pytest.raises(OperatorError, match="unknown"):
        jobs.start("rm")
    jobs.start("slow")
    with pytest.raises(OperatorError, match="still running"):
        jobs.start("hello")
    wait(jobs)
    jobs.start("hello")
    latest = wait(jobs)[0]
    assert (latest["name"], latest["output"], latest["exit_code"]) == ("hello", "hello\n", 3)
    assert Path(latest["log"]).read_text() == "hello\n"  # kept after the harness stops


def test_daily_status_shows_the_pair_the_human_and_only_agent_counts(tmp_path):
    record = tmp_path / "pairs.jsonl"
    assert daily_status(tmp_path, record, date(2026, 11, 19)) == {"date": "2026-11-19", "pair": None}
    record.write_text(json.dumps({"date": "2026-11-19", "game_id": 1011, "tl": "hunting", "br": "reflect"}) + "\n")
    play = session(tmp_path)
    play.start("daily")
    play.place("note")
    play.leave()
    agent = tmp_path / "daily/1011/a/trace.jsonl"
    env = FakeEnvironment("hunting", "reflect", {}, budget=1)
    with TraceWriter(agent, player="a", game=Game("daily")) as trace:
        trace.game_start(env.start(Game("daily")))
        result = env.place("lost")
        trace.placement(result)
        trace.game_end(result.observation)
    (tmp_path / "daily/1011/b").mkdir()  # an agent that hasn't started
    status = daily_status(tmp_path, record, date(2026, 11, 19))
    assert status["pair"]["game_id"] == 1011
    assert status["human"] == {"finished": False, "status": "in_progress", "placements": 1}
    assert (status["agents"], status["agents_finished"], status["human_done"]) == (2, 1, False)
    assert "budget-lost" not in json.dumps(status)  # counts only: no agent's result before --human-done


def test_browser_play_writes_the_relays_trace_and_resumes_and_refuses_a_second_attempt(tmp_path):
    play = session(tmp_path)
    started = play.start("daily")
    assert started == {"playing": True, "trace": "daily/1011/human/trace.jsonl", "status": "in_progress"}
    with pytest.raises(OperatorError, match="already in progress"):
        play.start("practice")
    play.place("Note")
    play.place("  ")  # a blank word is not a Placement
    play.leave()
    assert play.state() == {"playing": False}
    play.start("daily")  # resumes from the Trace
    play.place("note")
    end = play.place("write")
    assert end == {"playing": False, "trace": "daily/1011/human/trace.jsonl", "status": "won"}
    events = read_trace(tmp_path / "daily/1011/human/trace.jsonl")
    assert [e["event"] for e in events] == ["game_start", "placement", "incident", "placement", "placement",
                                            "game_end"]
    assert [(e["word"], e["outcome"]) for e in events if e["event"] == "placement"] == [
        ("note", "linked"), ("note", "refused"), ("write", "linked")]
    assert events[-1]["chain"] == ["twenty", "note", "write", "writing"]
    assert json.loads((tmp_path / "daily/1011/human/manifest.json").read_text())["relay"] is True
    with pytest.raises(OperatorError, match="already finished"):
        play.start("daily")


def test_a_site_error_is_an_incident_and_the_game_resumes(tmp_path):
    class Broken(FakeEnvironment):
        def _submit(self, word):
            raise LinxiconError("site down")

    play = session(tmp_path, connect=lambda d, g, s: Broken("twenty", "writing", SCORES))
    trace = play.start("practice")["trace"]
    with pytest.raises(OperatorError, match="site down.*start it again to resume"):
        play.place("note")
    assert play.state() == {"playing": False}
    events = read_trace(tmp_path / trace)
    assert events[-1]["event"] == "incident" and events[-1]["error"] == "LinxiconError"
    play.connect = fake_connect
    resumed = play.start("practice", resume=trace.removesuffix("/trace.jsonl"))
    assert resumed["trace"] == trace
    play.leave()
    with pytest.raises(OperatorError, match="only the human's own"):
        play.start("practice", resume="daily/1011/human")


@pytest.fixture
def server(tmp_path):
    def serve(operator):
        srv = make_server(tmp_path, 0, operator=operator)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_port}"

    servers = []
    yield serve
    for srv in servers:
        srv.shutdown()
        srv.server_close()


def operator(tmp_path, commands=None):
    return Operator(tmp_path, record_file=tmp_path / "pairs.jsonl",
                    jobs=Jobs(commands or {"record-daily": [sys.executable, "-c", "print('recorded')"]},
                              tmp_path / "harness-logs"),
                    play=session(tmp_path))


def test_only_the_harness_serves_operator_routes_and_only_to_local_json_requests(tmp_path, server):
    viewer = server(None)
    with httpx.Client(base_url=viewer) as client:
        assert client.get("/control").status_code == 404
        assert client.get("/api/status").status_code == 404
        assert client.post("/api/commands", json={"name": "record-daily"}).status_code == 501
        assert client.get("/api/games").json()["operator"] is False
    harness = server(operator(tmp_path))
    port = harness.rsplit(":", 1)[1]
    with httpx.Client(base_url=harness) as client:
        for path in ("/control", "/play", "/control.js", "/play.js", "/board.js"):
            assert client.get(path).status_code == 200
        assert client.post("/api/commands", content='{"name": "record-daily"}',
                           headers={"Content-Type": "text/plain"}).status_code == 415
        assert client.post("/api/commands", json={"name": "record-daily"},
                           headers={"Origin": "http://evil.example"}).status_code == 403
        assert client.get("/api/status", headers={"Host": f"evil.example:{port}"}).status_code == 403
        assert client.post("/api/commands", json=["record-daily"]).status_code == 400
        assert client.post("/api/commands", json={"name": "rm"}).status_code == 409
        assert client.post("/api/nothing", json={}).status_code == 404
        assert client.post("/api/commands", json={"name": "record-daily"},
                           headers={"Origin": f"http://localhost:{port}"}).status_code == 200


@pytest.mark.skipif(not shutil.which("google-chrome"), reason="Chrome required for harness interaction")
def test_browser_control_panel_and_play(tmp_path, server):
    # The Daily rolls over at 00:00 UTC, so "today" is the UTC date (the local date lags it in the US evening).
    (tmp_path / "pairs.jsonl").write_text(
        json.dumps({"date": datetime.now(UTC).date().isoformat(), "game_id": 1011, "tl": "twenty", "br": "writing"}) + "\n")
    url = server(operator(tmp_path))
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(f"{url}/control")
        page.get_by_role("button", name="Record the Daily pair").click()
        expect(page.locator(".job pre").first).to_have_text("recorded\n")
        expect(page.locator(".job summary").first).to_contain_text("done")

        page.get_by_role("link", name="Play", exact=True).click()
        page.get_by_role("button", name="Play today's Daily").click()
        expect(page.locator("#metric-left")).to_have_text("48")
        for word in ("note", "write"):
            page.get_by_label("Word").fill(word)
            page.get_by_label("Word").press("Enter")
            expect(page.locator("#placement-word")).to_have_text(word)
        expect(page.locator("#game-result")).to_have_text("Won")
        assert page.locator("#board text").all_text_contents() == ["twenty", "writing", "note", "write"]
        assert "writing0.766 •" in page.locator("#scores").inner_text().replace("\n", "").replace("\t", "")
        assert page.locator("#place-form").is_hidden()
        with page.expect_download() as result:
            page.get_by_role("button", name="Save PNG").click()
        destination = tmp_path / result.value.suggested_filename
        result.value.save_as(destination)
        assert destination.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

        page.goto(f"{url}/control")
        expect(page.locator("#status-human")).to_have_text("Finished: Won in 2 Placements")
        page.goto(url)
        expect(page.locator("#nav")).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(f"{url}/play")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert errors == []
        browser.close()
