"""Build the local scorer's files in data/local/ (see `scorer`).

    uv run build-local-scorer ~/datasets/numberbatch/numberbatch-en-19.08.txt.gz

The input is https://conceptnet.s3.amazonaws.com/downloads/2019/numberbatch/numberbatch-en-19.08.txt.gz.
Writes `vectors.npy` (unit float16, words Linxicon accepts only) and `vocab.tsv` (both gitignored), then
fits `map.json`: isotonic regression of "Pair Score clears the Link threshold" on the local score, over
every Pair Score observed in the Traces and the oracle cache, leaving out the pair set the trial plays.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from linxicon_agent.env.rules import LINK_THRESHOLD, WORD_RE
from linxicon_agent.local.scorer import DATA, MAP, MODEL, VECTORS, VOCAB, LocalScorer

HELD_OUT = ("model-2x2",)  # the local trials' pair set: its Traces never shape the map


def vectors(source: Path, data: Path) -> int:
    import nltk
    from wordfreq import zipf_frequency
    nltk.download("wordnet", quiet=True)
    from nltk.corpus import wordnet
    words, rows = [], []
    with gzip.open(source, "rt", encoding="utf-8") as f:
        next(f)
        for line in f:
            word, rest = line.split(" ", 1)
            if WORD_RE.fullmatch(word):
                words.append(word)
                rows.append(np.array(rest.split(), dtype=np.float32))
    m = np.vstack(rows)
    m /= np.linalg.norm(m, axis=1, keepdims=True)
    data.mkdir(parents=True, exist_ok=True)
    np.save(data / VECTORS.name, m.astype(np.float16))
    (data / VOCAB.name).write_text("".join(
        f"{w}\t{zipf_frequency(w, 'en'):.2f}\t{int(bool(wordnet.synsets(w)))}\n" for w in words))
    return len(words)


def observed(runs: Path) -> dict[tuple[str, str], float]:
    """Every observed Pair Score, keyed by the sorted pair, outside `HELD_OUT`."""
    out: dict[tuple[str, str], float] = {}
    cache = runs / "oracle_cache.json"
    if cache.exists():
        for key, s in json.loads(cache.read_text())["scores"].items():
            a, b = key.split("|")
            out[(a, b) if a < b else (b, a)] = s
    for trace in runs.rglob("trace.jsonl"):
        lines = trace.read_text().splitlines()
        if not lines or json.loads(lines[0]).get("pair_set") in HELD_OUT:
            continue
        for line in lines:
            e = json.loads(line)
            if e.get("event") == "placement":
                for other, s in e.get("scores") or []:
                    out[tuple(sorted((e["word"], other)))] = s
    return out


def weighted_isotonic(points: list[tuple[float, float, int]]) -> tuple[list[float], list[float]]:
    """Pool adjacent violators over (x, mean label, weight): each block's lowest x and mean label,
    a step function (the Link threshold is a cliff that interpolating between block means would blur)."""
    blocks: list[list[float]] = []  # [lowest x, sum_y·w, w]
    for x, y, w in sorted(points):
        blocks.append([x, y * w, w])
        while len(blocks) > 1 and blocks[-2][1] / blocks[-2][2] >= blocks[-1][1] / blocks[-1][2]:
            last = blocks.pop()
            blocks[-1] = [blocks[-1][0], blocks[-1][1] + last[1], blocks[-1][2] + last[2]]
    return [b[0] for b in blocks], [b[1] / b[2] for b in blocks]


def fit_map(runs: Path, data: Path) -> dict:
    scores = observed(runs)
    scorer = LocalScorer(data) if (data / MAP.name).exists() else _unmapped(data)
    bins: dict[float, list[float]] = {}  # local score to 3 decimals → [links, pairs]
    for (a, b), s in scores.items():
        b_ = bins.setdefault(round(scorer.score(a, b), 3), [0, 0])
        b_[0] += s >= LINK_THRESHOLD
        b_[1] += 1
    x, y = weighted_isotonic([(k, links / n, n) for k, (links, n) in bins.items()])
    links = sum(v[0] for v in bins.values())
    return {"model": MODEL, "pairs": len(scores), "links": int(links), "threshold": LINK_THRESHOLD, "kind": "step",
            "held_out": list(HELD_OUT),
            "vectors_sha256": hashlib.sha256((data / VECTORS.name).read_bytes()).hexdigest(),
            "x": [round(v, 6) for v in x], "y": [round(v, 6) for v in y]}


def _unmapped(data: Path) -> LocalScorer:
    """A scorer before any map exists: write an identity map so it loads, then fit the real one."""
    (data / MAP.name).write_text(json.dumps({"model": MODEL, "x": [0.0, 1.0], "y": [0.0, 1.0]}))
    return LocalScorer(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("numberbatch", type=Path, nargs="?",
                        help="numberbatch-en-19.08.txt.gz (omit to refit the map only)")
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    args = parser.parse_args(argv)
    if args.numberbatch:
        print(f"{DATA / VECTORS.name}: {vectors(args.numberbatch.expanduser(), DATA)} words")
    result = fit_map(args.runs, DATA)
    (DATA / MAP.name).write_text(json.dumps(result, indent=1) + "\n")
    print(f"{DATA / MAP.name}: {result['pairs']} pairs, {result['links']} Links, {len(result['x'])} steps, "
          f"sha256 {hashlib.sha256((DATA / MAP.name).read_bytes()).hexdigest()}")
    return 0
