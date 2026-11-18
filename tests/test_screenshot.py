"""Screenshots of the game's page, taken with the Player's cookie (needs a local Chrome)."""

import http.server
import json
import shutil
import threading
import time

import pytest

from linxicon_agent.runner.screenshot import Screenshots

pytestmark = pytest.mark.skipif(not shutil.which("google-chrome"), reason="needs Chrome")


@pytest.fixture
def site():
    """A local stand-in for linxicon.com that remembers the cookies each page load sent."""
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("cookie")))
            body = b"<html><body><h1>board</h1></body></html>"
            self.send_response(200)
            self.send_header("content-type", "text/html")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()


def test_each_screenshot_loads_the_page_with_the_players_cookie(tmp_path, site):
    url, seen = site
    jar = tmp_path / "jar.json"
    jar.write_text(json.dumps([{"name": "player", "value": "p-1", "domain": "127.0.0.1", "path": "/"}]))
    shots = Screenshots(jar, "daily", tmp_path / "shots", base_url=url)
    try:
        first = shots.take(1)
        shots.take(2)
    finally:
        shots.close()
    assert first == tmp_path / "shots" / "01.png"
    assert sorted(p.name for p in (tmp_path / "shots").iterdir()) == ["01.png", "02.png", "latest.png"]
    assert (tmp_path / "shots" / "01.png").read_bytes()[:4] == b"\x89PNG"
    assert [s for s in seen if s[0] == "/play/daily"] == [("/play/daily", "player=p-1")] * 2


def test_a_screenshot_waits_for_the_page_to_settle(tmp_path, site):
    url, _ = site
    shots = Screenshots(tmp_path / "jar.json", "daily", tmp_path / "shots", base_url=url)
    try:
        start = time.monotonic()
        shots.take(1, settle=0)
        quick = time.monotonic() - start
        start = time.monotonic()
        shots.take(2, settle=1.5)
        settled = time.monotonic() - start
    finally:
        shots.close()
    assert settled >= 1.5 > quick
