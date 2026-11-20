# linxicon_agent
An LLM + JEV (Categorizer) Powered AI Agent to Solve the Webgame Linxicon

Browse recorded Games with `uv run browse-games`, then open
http://127.0.0.1:8765. See the [runbook](docs/runbook.md#browse-and-replay-recorded-games)
for replay controls and the CLI commands that record Games.

`uv run harness` serves the same viewer plus the control panel
(http://127.0.0.1:8765/control) and browser play (http://127.0.0.1:8765/play). See
the [runbook](docs/runbook.md#control-panel-and-browser-play-harness).
