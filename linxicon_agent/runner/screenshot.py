"""Screenshots of the game's own page, as the Player's cookie sees it.

A headless Chrome (the system install, via Playwright) loads `/play/<mode>`
with the cookies from the Player's jar and saves the page as a PNG. It only
loads the page, as a human's browser would; it places nothing.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from playwright.sync_api import sync_playwright

from linxicon_agent.adapter.client import BASE_URL

VIEWPORT = {"width": 1280, "height": 1000}


class Screenshots:
    def __init__(self, jar: Path, mode: str, out_dir: Path, *, base_url: str = BASE_URL) -> None:
        self.jar, self.url, self.out_dir = jar, f"{base_url}/play/{mode}", out_dir
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(channel="chrome", headless=True)
        self._context = self._browser.new_context(viewport=VIEWPORT)
        self._page = self._context.new_page()

    def take(self, n: int) -> Path:
        """Screenshot the page now (after Placement `n`); also kept as `latest.png`."""
        self._context.clear_cookies()
        cookies = json.loads(self.jar.read_text()) if self.jar.exists() else []
        if cookies:
            self._context.add_cookies([{"name": c["name"], "value": c["value"], "domain": c["domain"] or "linxicon.com",
                                        "path": c["path"] or "/"} for c in cookies])
        self._page.goto(self.url, wait_until="networkidle")
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / f"{n:02d}.png"
        self._page.screenshot(path=path)
        shutil.copyfile(path, self.out_dir / "latest.png")
        return path

    def close(self) -> None:
        self._browser.close()
        self._pw.stop()
