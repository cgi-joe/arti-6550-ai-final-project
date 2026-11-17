"""Test helpers shared across test modules: a recorded linxicon.com and recorded rounds."""

import json
from pathlib import Path

import httpx

from linxicon_agent.adapter.client import LinxiconClient
from linxicon_agent.env.environment import FakeEnvironment

LINX = Path(__file__).parent / "fixtures" / "linxicon"


class RecordedSite:
    """Answers like linxicon.com from recorded responses: pages in order, submits by word."""

    def __init__(self, pages: list[str], submits: dict[str, str]) -> None:
        self.pages = [(LINX / p).read_text() for p in pages]
        self.submits = {w: (LINX / f).read_text() for w, f in submits.items()}
        self.requests: list[httpx.Request] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        if req.method == "GET":
            return httpx.Response(200, text=self.pages.pop(0))
        if req.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"):
            return httpx.Response(302, headers={"location": "/play/practice"})
        word = json.loads(req.content)["t"]["a"][0]["p"]["v"][1]["s"]
        return httpx.Response(200, text=self.submits[word])

    def client(self) -> LinxiconClient:
        return LinxiconClient(functions={n: n[0] * 64 for n in ["submit-linxicon-practice-word",
                                                                 "retry-linxicon-practice", "new-linxicon-practice"]},
                              transport=httpx.MockTransport(self), sleep=lambda s: None)


ROUND = LINX / "eviction_round" / "submits.json"


def eviction_round_env() -> tuple[FakeEnvironment, list[str]]:
    """The recorded weapon/desire round, offline: its real Pair Scores and Placement order."""
    submits = json.loads(ROUND.read_text())
    scores = {(s["word"], w): v for s in submits for w, v in s["scores"]}
    return FakeEnvironment("weapon", "desire", scores), [s["word"] for s in submits]
