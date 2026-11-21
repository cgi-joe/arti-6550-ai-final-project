"""The viewer replays recorded state and never exposes a hidden Daily Trace."""

import shutil
import threading

import httpx
import pytest
from helpers import eviction_round_env
from playwright.sync_api import expect, sync_playwright

from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.harness.server import TraceStore, make_server
from linxicon_agent.trace.trace import TraceWriter


def record(path, *, player="human", game_type="practice", trial=False, **tags):
    game = Game(game_type)
    env = FakeEnvironment("hot", "cold", {("warm", "hot"): 0.7, ("warm", "cold"): 0.5})
    with TraceWriter(path, player=player, game=game, trial=trial, **tags) as trace:
        trace.game_start(env.start(game))
        trace.placement(env.place("x"))
        trace.turn(n=2, generator="c" if trial else None,
                   anchor={"start": "hot", "target": "cold", "score": None},
                   candidates=[{"word": "warm", "intended_links": ["hot", "cold"],
                                "P_S": .7, "P_T": .5, "V": .6, "batch": 0}],
                   selected="warm", selection_reason="best_value")
        result = env.place("warm")
        trace.placement(result)
        trace.game_end(result.observation)


@pytest.fixture
def running_server(tmp_path):
    server = make_server(tmp_path, 0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    worker.join()
    server.server_close()


def test_replay_matches_the_environment_including_refusals_and_evictions(tmp_path):
    env, words = eviction_round_env()
    path = tmp_path / "practice/human/one/trace.jsonl"
    expected = []
    with TraceWriter(path, player="human", game=Game("practice")) as trace:
        expected.append(env.start(Game("practice")))
        trace.game_start(expected[-1])
        for word in words[:3] + ["x"] + words[3:]:
            result = env.place(word)
            trace.placement(result)
            expected.append(result.observation)
    replay = TraceStore(tmp_path).replay("practice/human/one/trace.jsonl")
    assert len(replay["frames"]) == len(expected)
    for frame, obs in zip(replay["frames"], expected, strict=True):
        assert frame["board"] == obs.board
        assert {(x["a"], x["b"], x["score"]) for x in frame["links"]} == {
            (x.a, x.b, x.score) for x in obs.links}
        assert frame["left"] == obs.placements_left
    assert any(f["placement"] and f["placement"]["evicted"] for f in replay["frames"])


def test_daily_visibility_is_enforced_on_list_and_direct_reads(tmp_path, running_server):
    record(tmp_path / "daily/1010/human/trace.jsonl", game_type="daily")
    record(tmp_path / "daily/1010/agent/trace.jsonl", player="agent", game_type="daily")
    with httpx.Client(base_url=running_server) as client:
        data = client.get("/api/games").json()
        assert data["hidden"] == 1
        assert [g["player"] for g in data["games"]] == ["human"]
        assert client.get("/api/replay", params={"id": "daily/1010/agent/trace.jsonl"}).status_code == 403
        # Alias the hidden Trace through another directory: resolving it must
        # preserve its Daily visibility rule.
        alias = tmp_path / "practice/alias"
        alias.parent.mkdir()
        alias.symlink_to(tmp_path / "daily/1010/agent", target_is_directory=True)
        assert client.get("/api/replay", params={"id": "practice/alias/trace.jsonl"}).status_code == 403
        (tmp_path / "daily/1010/human_done").touch()
        assert client.get("/api/replay", params={"id": "daily/1010/agent/trace.jsonl"}).status_code == 200
        assert client.get("/api/games").json()["hidden"] == 0


def test_a_trial_daily_is_visible_once_its_daily_is_human_done(tmp_path, running_server):
    trial = "trials/b-trial/20261121T0100Z/01/trace.jsonl"
    record(tmp_path / "daily/1010/human/trace.jsonl", game_type="daily")
    record(tmp_path / trial, player="b-trial", game_type="daily", trial=True, daily=1010)
    with httpx.Client(base_url=running_server) as client:
        assert client.get("/api/replay", params={"id": trial}).status_code == 403
        (tmp_path / "daily/1010/human_done").touch()
        assert client.get("/api/replay", params={"id": trial}).status_code == 200
        assert client.get("/api/games").json()["hidden"] == 0


def test_only_trace_api_and_static_assets_are_served(tmp_path, running_server):
    outside = tmp_path.parent / "outside-viewer/trace.jsonl"
    record(outside)
    (tmp_path / "alias").symlink_to(outside.parent, target_is_directory=True)
    (tmp_path / "jar.json").write_text('{"cookie": "private"}')
    with httpx.Client(base_url=running_server) as client:
        for path in ("/", "/app.js", "/style.css"):
            assert client.get(path).status_code == 200
        for trace_id in ("../outside-viewer/trace.jsonl", str(outside), "alias/trace.jsonl", "jar.json"):
            assert client.get("/api/replay", params={"id": trace_id}).status_code == 404
        assert client.get("/jar.json").status_code == 404
        assert client.post("/api/replay").status_code == 501


def test_incomplete_write_and_bad_record_do_not_hide_other_games(tmp_path):
    path = tmp_path / "practice/human/one/trace.jsonl"
    record(path)
    with path.open("a") as output:
        output.write('{"event": "turn"')
    malformed = tmp_path / "practice/bad/trace.jsonl"
    malformed.parent.mkdir()
    malformed.write_text("bad json\n")
    store = TraceStore(tmp_path)
    assert len(store.replay("practice/human/one/trace.jsonl")["frames"]) == 3
    listing = store.list_games()
    assert len(listing["games"]) == 1
    assert listing["unreadable"] == 1
    with path.open("a") as output:
        output.write("\n")
    with pytest.raises(ValueError, match="invalid JSON"):
        store.replay("practice/human/one/trace.jsonl")


def test_failed_turn_without_a_placement_remains_visible(tmp_path):
    path = tmp_path / "trials/test/trace.jsonl"
    game = Game("practice")
    with TraceWriter(path, player="test", game=game, trial=True) as trace:
        trace.game_start(FakeEnvironment("hot", "cold", {}).start(game))
        trace.turn(n=1, candidates=[], error="request failed")
        trace.incident("request failed")
    replay = TraceStore(tmp_path).replay("trials/test/trace.jsonl")
    assert replay["game"]["trial"]
    assert not replay["game"]["complete"]
    assert replay["pending_turns"][0]["error"] == "request failed"
    assert replay["incidents"][0]["error"] == "request failed"


@pytest.mark.skipif(not shutil.which("google-chrome"), reason="Chrome required for viewer interaction")
def test_browser_replay_filters_exports_and_mobile_layout(tmp_path, running_server):
    record(tmp_path / "practice/human/one/trace.jsonl")
    record(tmp_path / "trials/test/one/trace.jsonl", player="test-agent", trial=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(running_server)
        page.locator(".game-card").filter(has_text="test-agent").click()
        page.locator("#viewer").wait_for(state="visible")
        assert page.locator("#metric-placement").inner_text() == "2 / 48"
        assert page.locator("#board text").all_text_contents() == ["hot", "cold", "warm"]
        assert page.locator("#candidates tbody tr").count() == 1
        assert "Selected word" in page.locator("#candidates").inner_text()
        page.get_by_role("button", name="Previous Placement", exact=True).click()
        assert "Refused" in page.locator("#placement-outcome").inner_text()
        assert page.locator("#board text").all_text_contents() == ["hot", "cold"]
        page.get_by_role("button", name="First Placement", exact=True).click()
        assert page.locator("#metric-left").inner_text() == "48"
        page.get_by_role("button", name="Play", exact=True).click()
        expect(page.locator("#play")).to_have_text("Play")
        assert page.locator("#metric-left").inner_text() == "46"
        for format in ("SVG", "PNG"):
            with page.expect_download() as result:
                page.get_by_role("button", name=f"Save {format}").click()
            download = result.value
            destination = tmp_path / download.suggested_filename
            download.save_as(destination)
            data = destination.read_bytes()
            if format == "PNG":
                assert data.startswith(b"\x89PNG\r\n\x1a\n")
            else:
                assert b"warm" in data and b"<svg" in data
        page.get_by_role("searchbox").fill("no-such-word")
        assert page.locator(".game-card").count() == 0
        page.get_by_role("searchbox").fill("")
        page.get_by_label("Player type", exact=True).select_option("c")
        assert page.locator(".game-card").count() == 1
        assert "test-agent" in page.locator(".game-card").inner_text()
        page.get_by_role("searchbox").fill("human")
        assert page.locator(".game-card").count() == 0
        page.get_by_label("Player type", exact=True).select_option("human")
        assert page.locator(".game-card").count() == 1
        page.get_by_label("Player type", exact=True).select_option("")
        page.get_by_role("searchbox").fill("human")
        assert page.locator(".game-card").count() == 1
        page.locator("#status").select_option("lost")
        assert page.locator(".game-card").count() == 0
        page.locator("#status").select_option("")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert errors == []
        browser.close()
