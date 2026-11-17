"""Trace round-trip: any Placement's Board and Links can be rebuilt from the Trace."""

import json
import subprocess
from pathlib import Path

from linxicon_agent.env.environment import FakeEnvironment, Game
from linxicon_agent.trace.trace import TraceWriter, board_at, read_trace, write_manifest

ROUND = Path(__file__).parent / "fixtures" / "linxicon" / "eviction_round" / "submits.json"


def eviction_round_env() -> tuple[FakeEnvironment, list[str]]:
    """The recorded weapon/desire round, offline: its real Pair Scores and Placement order."""
    submits = json.loads(ROUND.read_text())
    scores = {(s["word"], w): v for s in submits for w, v in s["scores"]}
    return FakeEnvironment("weapon", "desire", scores), [s["word"] for s in submits]


def test_every_placements_board_and_links_can_be_rebuilt_from_the_trace(tmp_path):
    env, words = eviction_round_env()
    path = tmp_path / "trace.jsonl"
    with TraceWriter(path, player="test", game=Game("practice")) as trace:
        trace.game_start(env.start(Game("practice")))
        seen = []
        for w in words[:3] + ["x"] + words[3:]:  # a Refused Placement too
            trace.turn(candidates=[w])
            r = env.place(w)
            trace.placement(r)
            seen.append(r)
        trace.game_end(seen[-1].observation)

    events = read_trace(path)
    assert [e["event"] for e in events][:3] == ["game_start", "turn", "placement"]
    assert events[-1]["event"] == "game_end"
    assert any(r.evicted for r in seen)  # the round's eviction is in there
    for r in seen:
        board, links = board_at(events, r.placement.n)
        assert board == r.observation.board
        assert set(links) == set(r.observation.links)


def test_the_run_manifest_records_the_commit_and_the_run_settings(tmp_path):
    path = write_manifest(tmp_path, players=["a", "b"], trial=True)
    manifest = json.loads(path.read_text())
    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert path == tmp_path / "manifest.json"
    assert manifest["commit"] == head and "dirty" in manifest and "started_at" in manifest
    assert manifest["players"] == ["a", "b"] and manifest["trial"] is True
