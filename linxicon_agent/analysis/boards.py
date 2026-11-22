"""Board renders for the report: a Game's final Board, drawn by the viewer's own `renderBoard` in headless
Google Chrome (as the harness tests use)."""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

from linxicon_agent.harness.server import TraceStore

BOARD_JS = Path(__file__).resolve().parents[1] / "harness" / "static" / "board.js"

RENDER = """([frame, tl, br]) => {
  const svg = document.getElementById("board");
  renderBoard(svg, frame, tl, br);
  const clone = svg.cloneNode(true);
  clone.setAttribute("width", 1800);
  clone.setAttribute("height", Math.round(1800 * svg.viewBox.baseVal.height / svg.viewBox.baseVal.width));
  return new XMLSerializer().serializeToString(clone);
}"""


def render_boards(runs: Path, trace_ids: dict[str, str], out: Path) -> None:
    """Write `<name>.svg` and `<name>.png` under `out` for each `name: trace id`: the Board after its last
    Placement, with the Chain (if any) highlighted, exactly as the viewer shows it."""
    if not trace_ids:
        return
    out.mkdir(parents=True, exist_ok=True)
    store = TraceStore(runs)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 900, "height": 600}, device_scale_factor=2)
        page.set_content('<body style="margin:0"><svg id="board" xmlns="http://www.w3.org/2000/svg" '
                         'style="display:block;width:900px"></svg></body>')
        page.add_script_tag(path=str(BOARD_JS))
        for name, trace_id in trace_ids.items():
            replay = store.replay(trace_id)
            game = replay["game"]
            svg = page.evaluate(RENDER, [replay["frames"][-1], game["tl"], game["br"]])
            (out / f"{name}.svg").write_text(svg)
            page.locator("#board").screenshot(path=out / f"{name}.png")
        browser.close()
