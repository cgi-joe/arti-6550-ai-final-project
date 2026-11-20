"""Compare: one pair's Games across Players, side by side, with the viewer's Daily visibility rule."""

import shutil
import threading

import pytest
from playwright.sync_api import sync_playwright

from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.harness.server import TraceStore, make_server
from linxicon_agent.trace.trace import TraceWriter

SCORES = {("warm", "hot"): 0.7, ("warm", "cold"): 0.5, ("ice", "cold"): 0.8}


def record(path, words, *, player, game_type="practice", tl="hot", br="cold", trial=False):
    game = Game(game_type)
    env = FakeEnvironment(tl, br, SCORES)
    with TraceWriter(path, player=player, game=game, trial=trial) as trace:
        trace.game_start(env.start(game))
        for word in words:
            result = env.place(word)
            trace.placement(result)
        trace.game_end(result.observation)


def test_compare_groups_one_pair_across_players_and_keeps_daily_agents_hidden(tmp_path):
    record(tmp_path / "practice/human/one/trace.jsonl", ["x", "warm"], player="human")
    record(tmp_path / "trials/t/1/01/trace.jsonl", ["ice"], player="t", trial=True)
    record(tmp_path / "trials/u/1/01/trace.jsonl", ["warm"], player="u", tl="cold", br="hot")
    record(tmp_path / "daily/1010/human/trace.jsonl", ["warm"], player="human", game_type="daily")
    record(tmp_path / "daily/1010/agent/trace.jsonl", ["warm"], player="agent", game_type="daily")

    practice = TraceStore(tmp_path).compare("practice", "hot", "cold")
    assert practice["hidden"] == 0
    games = {g["game"]["player"]: g for g in practice["games"]}
    assert set(games) == {"human", "t"}
    assert games["human"]["game"]["status"] == "won"
    assert games["human"]["game"]["placements"] == 2
    assert games["human"]["frames"][-1]["chain"] == ["hot", "warm", "cold"]
    assert games["t"]["game"]["status"] == "in_progress"
    assert games["t"]["game"]["trial"]

    daily = TraceStore(tmp_path).compare("daily", "hot", "cold")
    assert [g["game"]["player"] for g in daily["games"]] == ["human"]
    assert daily["hidden"] == 1
    (tmp_path / "daily/1010/human_done").touch()
    daily = TraceStore(tmp_path).compare("daily", "hot", "cold")
    assert sorted(g["game"]["player"] for g in daily["games"]) == ["agent", "human"]
    assert daily["hidden"] == 0


@pytest.fixture
def viewer(tmp_path):
    server = make_server(tmp_path, 0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    worker.join()
    server.server_close()


@pytest.mark.skipif(not shutil.which("google-chrome"), reason="Chrome required for the compare page")
def test_browser_compares_a_pair_side_by_side_and_steps_every_board_together(tmp_path, viewer):
    record(tmp_path / "practice/human/one/trace.jsonl", ["x", "warm"], player="human")
    record(tmp_path / "trials/t/1/01/trace.jsonl", ["ice"], player="trial-agent", trial=True)
    record(tmp_path / "practice/human/two/trace.jsonl", ["warm"], player="human", tl="cold", br="hot")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(viewer)
        page.get_by_role("link", name="Compare").click()
        page.get_by_label("Pair").select_option(label="hot → cold · Practice · 2 Games")
        columns = page.locator(".compare-column")
        columns.first.wait_for()
        assert columns.count() == 2
        human = columns.filter(has_text="human")
        assert "Won" in human.inner_text()
        assert "hot → warm → cold" in human.inner_text()
        trial = columns.filter(has_text="trial-agent")
        assert "trial" in trial.locator(".eyebrow").inner_text().lower()
        assert human.locator("svg text").all_text_contents() == ["hot", "cold", "warm"]
        page.get_by_label("Placement", exact=True).fill("1")
        assert human.locator("svg text").all_text_contents() == ["hot", "cold"]
        assert trial.locator("svg text").all_text_contents() == ["hot", "cold", "ice"]
        with page.expect_navigation():
            human.get_by_role("link", name="Open in viewer").click()
        page.locator("#viewer").wait_for(state="visible")
        assert page.locator("#game-path").inner_text() == "practice/human/one/trace.jsonl"
        page.set_viewport_size({"width": 390, "height": 844})
        page.go_back()
        columns.first.wait_for()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert errors == []
        browser.close()


def test_dry_runs_compare_apart_from_the_real_daily(tmp_path):
    record(tmp_path / "daily/1010/human/trace.jsonl", ["warm"], player="human", game_type="daily")
    record(tmp_path / "dry-run/2026-11-17/daily/a/trace.jsonl", ["ice"], player="a", game_type="daily")
    store = TraceStore(tmp_path)
    assert [g["game"]["id"] for g in store.compare("daily", "hot", "cold")["games"]] == [
        "daily/1010/human/trace.jsonl"]
    assert [g["game"]["id"] for g in store.compare("dry-run", "hot", "cold")["games"]] == [
        "dry-run/2026-11-17/daily/a/trace.jsonl"]
