"""Fit the calibration map: isotonic regression of oracle Link outcomes on raw Jev p.

The labeled data are the prototype's 36 turns (prototype/jev-scoring, issue #7): 724
(Candidate, Board word) pairs with their exact Pair Scores from the offline oracle.
The first run asks Jev the batched question for every turn's Board words (108 paid
requests, about $0.01) and saves the answers; later runs refit from the saved answers.

    uv run fit-calibration
"""

from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from linxicon_agent.env.rules import LINK_THRESHOLD
from linxicon_agent.jev.client import MODEL, JevClient

DATA = Path(__file__).resolve().parents[2] / "data" / "calibration"
TURNS = DATA / "oracle_turns.jsonl"


def map_path(model: str = MODEL) -> Path:
    return DATA / f"{model.replace('/', '_')}.json"


def answers_path(model: str = MODEL) -> Path:
    return DATA / f"{model.replace('/', '_')}.answers.jsonl"


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def collect(turns: list[dict], client: JevClient) -> list[dict]:
    """One request per (turn, Board word), as the Agent sends them."""
    jobs = [(i, w) for i, t in enumerate(turns) for w in t["board"]]

    def one(job: tuple[int, str]) -> dict:
        i, w = job
        p, usage = client.link_p(w, turns[i]["candidates"])
        return {"turn": i, "board_word": w, "p": p, "usage": usage}

    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(one, jobs))


def isotonic(points: list[tuple[float, float]]) -> tuple[list[float], list[float]]:
    """Pool adjacent violators over (p, label): returns each block's mean p and mean label."""
    blocks: list[list[float]] = []  # [sum_p, sum_label, n]
    for p, y in sorted(points):
        blocks.append([p, y, 1])
        while len(blocks) > 1 and blocks[-2][1] / blocks[-2][2] >= blocks[-1][1] / blocks[-1][2]:
            last = blocks.pop()
            blocks[-1] = [a + b for a, b in zip(blocks[-1], last)]
    return [b[0] / b[2] for b in blocks], [b[1] / b[2] for b in blocks]


def fit(turns: list[dict], answers: list[dict], model: str) -> dict:
    # A pair recurs when a Candidate is proposed again on a later turn: average its p.
    seen: dict[tuple[str, str], list[float]] = {}
    label: dict[tuple[str, str], float] = {}
    for a in answers:
        for c in turns[a["turn"]]["candidates"]:
            seen.setdefault((c, a["board_word"]), []).append(a["p"][c])
            label[(c, a["board_word"])] = float(turns[a["turn"]]["scores"][c][a["board_word"]] >= LINK_THRESHOLD)
    points = [(sum(ps) / len(ps), label[k]) for k, ps in seen.items()]
    x, y = isotonic(points)
    return {"model": model, "pairs": len(points), "links": int(sum(label for _, label in points)),
            "threshold": LINK_THRESHOLD,
            "source_sha256": hashlib.sha256(TURNS.read_bytes() + answers_path(model).read_bytes()).hexdigest(),
            "x": [round(v, 6) for v in x], "y": [round(v, 6) for v in y]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=MODEL)
    args = parser.parse_args(argv)
    turns = read_jsonl(TURNS)
    if not answers_path(args.model).exists():
        with JevClient(model=args.model) as client:
            rows = collect(turns, client)
        answers_path(args.model).write_text("".join(json.dumps(r) + "\n" for r in rows))
        print(f"Sent {len(rows)} Jev requests: ${sum(r['usage']['cost_usd'] for r in rows):.5f}")
    result = fit(turns, read_jsonl(answers_path(args.model)), args.model)
    map_path(args.model).write_text(json.dumps(result, indent=1) + "\n")
    print(f"{map_path(args.model)}: {result['pairs']} pairs, {result['links']} Links, {len(result['x'])} steps, "
          f"sha256 {hashlib.sha256(map_path(args.model).read_bytes()).hexdigest()}")
    return 0
