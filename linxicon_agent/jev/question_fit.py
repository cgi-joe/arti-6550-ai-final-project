"""fit-jev-question: Jev's calibration map for another question, on the refit's placed-word pairs.

`refit-calibration` fits the `strong` question's map on each placed word's raw p against each Anchor word,
read from the Traces. Another question has no raw p in any Trace, so this asks Jev for it, one request per
Anchor word with up to 10 placed words (Jev sees no game context, so pairs from different turns can share a
request). Answers are cached in data/calibration/<model>.<question>.answers.jsonl; a rerun asks only for
missing pairs. It then fits the same isotonic map and prints both questions' AUC on the same pairs.

τ is not re-matched: matching needs every scored Candidate's p, about 30 times the requests. The map keeps
the placed-word map's `tau_matched`, since both are fit on the same placed-word pairs (docs/jev-game-question.md).

    uv run fit-jev-question --question game
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from linxicon_agent.env.rules import LINK_THRESHOLD
from linxicon_agent.jev.client import MODEL, QUESTIONS, JevClient
from linxicon_agent.jev.fit import DATA, isotonic, read_jsonl
from linxicon_agent.jev.refit import placed_map_path, training_traces, turns
from linxicon_agent.runner.run_daily import DEFAULT_RUNS
from linxicon_agent.trace.trace import read_trace

BATCH = 10  # Candidates per request, as the Agent sends them


def question_map_path(question: str, model: str = MODEL) -> Path:
    return DATA / f"{model.replace('/', '_')}.{question}.json"


def answers_path(question: str, model: str = MODEL) -> Path:
    return DATA / f"{model.replace('/', '_')}.{question}.answers.jsonl"


def labelled(runs: Path) -> dict[tuple[str, str], tuple[bool, float]]:
    """(placed word, Anchor word) → (Linked, the `strong` question's raw p), the refit's training points."""
    out = {}
    for path in training_traces(runs):
        for t, _, placement in turns(read_trace(path)):
            if placement is None or placement["outcome"] == "refused" or placement["word"] != t["selected"]:
                continue
            c = next((c for c in t["candidates"] if c["word"] == t["selected"] and "p_raw" in c), None)
            if c is None:
                continue
            scores = dict(map(tuple, placement["scores"]))
            for w in (t["anchor"]["start"], t["anchor"]["target"]):
                if w in scores and w in c["p_raw"] and w not in (c.get("p_kb") or {}):
                    out[(c["word"], w)] = (scores[w] >= LINK_THRESHOLD, c["p_raw"][w])
    return out


def ask(pairs: list[tuple[str, str]], client: JevClient) -> list[dict]:
    """Raw p for each (word, board word) pair, one request per board word and batch."""
    by_board: dict[str, list[str]] = defaultdict(list)
    for word, board in pairs:
        by_board[board].append(word)
    jobs = [(b, ws[i:i + BATCH]) for b, ws in by_board.items() for i in range(0, len(ws), BATCH)]

    def one(job: tuple[str, list[str]]) -> dict:
        board, words = job
        p, usage = client.link_p(board, words)
        return {"board_word": board, "p": p, "usage": usage}

    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(one, jobs))


def auc(points: list[tuple[float, bool]]) -> float:
    """Mann–Whitney AUC, ties counted half."""
    pos = sorted(p for p, y in points if y)
    neg = sorted(p for p, y in points if not y)
    wins = 0.0
    for p in pos:
        lo = sum(1 for q in neg if q < p)
        ties = sum(1 for q in neg if q == p)
        wins += lo + ties / 2
    return wins / (len(pos) * len(neg))


def fit_question(runs: Path, question: str, model: str = MODEL) -> tuple[dict, dict]:
    points = labelled(runs)
    answers: dict[tuple[str, str], float] = {}
    for row in read_jsonl(answers_path(question, model)):
        for word, p in row["p"].items():
            answers[(word, row["board_word"])] = p
    pts = [(answers[k], linked) for k, (linked, _) in points.items()]
    x, y = isotonic([(p, float(linked)) for p, linked in pts])
    placed = json.loads(placed_map_path(model).read_text())
    keys = sorted(f"{w}|{b}" for w, b in points)
    result = {"model": model, "question": question, "pairs": len(pts), "links": sum(l for _, l in pts),
              "threshold": LINK_THRESHOLD, "fit_on": placed["fit_on"], "games": placed["games"],
              "source_sha256": hashlib.sha256("\n".join(keys).encode()).hexdigest(),
              "tau_matched": placed["tau_matched"], "tau_from": placed_map_path(model).name,
              "x": [round(v, 6) for v in x], "y": [round(v, 6) for v in y]}
    report = {"auc_" + question: auc(pts), "auc_strong_in_traces": auc([(p, l) for l, p in points.values()])}
    return result, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--question", required=True, choices=sorted(QUESTIONS),
                        help="strong re-asks the Roster question the same way, as a control")
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    parser.add_argument("--cap-usd", type=float, default=1.0, help="most this run may spend on Jev")
    args = parser.parse_args(argv)
    path = answers_path(args.question)
    have = {(w, r["board_word"]) for r in read_jsonl(path) for w in r["p"]} if path.exists() else set()
    missing = sorted(set(labelled(args.runs)) - have)
    if missing:
        spent = []

        def before_call() -> None:
            if sum(spent) >= args.cap_usd:
                raise RuntimeError(f"fit-jev-question: spend cap ${args.cap_usd} reached")

        with JevClient(question=args.question, before_call=before_call,
                       on_usage=lambda u: spent.append(u["cost_usd"])) as client:
            rows = ask(missing, client)
        with path.open("a") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)
        print(f"Sent {len(rows)} Jev requests for {len(missing)} pairs: ${sum(spent):.4f}")
    result, report = fit_question(args.runs, args.question)
    out = question_map_path(args.question)
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(f"{out}: {result['pairs']} pairs, {result['links']} Links, {len(result['x'])} steps, "
          + ", ".join(f"{k} {v:.4f}" for k, v in report.items())
          + f", sha256 {hashlib.sha256(out.read_bytes()).hexdigest()}")
    return 0
