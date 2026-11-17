"""Smoke test of the Linxicon adapter against the live site (spec §3).

Plays Practice Games only, on one fresh cookie, and checks:

1. `connections` in every Placement response covers every Board word.
2. A finished game (won and lost) still renders its Board.
3. Same-cookie Practice retry replays the same pair after a won round, after
   a lost round, and 20 times in a row.
4. Retry on a day-old round: the run saves the round, and
   `smoke-test --day-old <file>` checks it a day later.

To win a round the smoke test finds a bridge with the offline `Oracle`. The
smoke test is not a Player, so this is within the spec's offline-only rule.
Every raw response is saved under the run directory for use as test fixtures.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from linxicon_agent.adapter.client import GameState, LinxiconClient
from linxicon_agent.adapter.oracle import Oracle

LINK = 0.3995
BRIDGE_MARGIN = 0.41  # only trust bridges a little above the cutoff
MAX_PAIRS = 5  # Practice pairs to try before giving up on a win
SEARCH_BUDGET = 250  # requests; no new pair is tried once the search has used this many
WORDLIST = Path(__file__).with_name("common_words.txt")


class Smoke:
    def __init__(self, run_dir: Path, seed: int, oracle_cache: Path | None = None) -> None:
        self.run_dir = run_dir
        self.responses = run_dir / "responses"
        self.responses.mkdir(parents=True, exist_ok=True)
        self.n = 0
        self.client = LinxiconClient(run_dir / "jar.json", on_response=self.save_response)
        self.oracle = Oracle(self.client, oracle_cache)
        self.rng = random.Random(seed)
        lines = [line for line in WORDLIST.read_text().splitlines() if not line.startswith("#")]
        self.vocab = sorted({w for line in lines for w in line.split() if re.fullmatch(r"[a-z]{3,15}", w)})
        self.rng.shuffle(self.vocab)
        self.checks: list[dict[str, Any]] = []

    def save_response(self, label: str, r: httpx.Response) -> None:
        if label == "asset":
            return
        self.n += 1
        (self.responses / f"{self.n:04d}-{label}.txt").write_text(r.text)

    def check(self, name: str, ok: bool, **detail: Any) -> bool:
        self.checks.append({"check": name, "ok": ok, **detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {json.dumps(detail, default=str)[:200]}")
        return ok

    # --- steps ------------------------------------------------------------

    def place(self, game: GameState, words: list[str], *, stop_when_over: bool = True) -> GameState:
        """Place `words` in order, checking score coverage; return the reloaded game."""
        board = list(game.words)
        revision = game.session.revision
        for word in words:
            if word in board:
                continue
            r = self.client.submit_practice(play_id=game.session.play_id, round_id=game.session.round_id,
                                            word=word, base_revision=revision)
            if r.kind == "rejected" and r.reason == "invalid_word":
                continue
            if r.kind != "updated":
                raise RuntimeError(f"unexpected submit result for {word!r}: {r}")
            scored = {w for w, _ in r.scores}
            if scored != set(board):
                self.check("connections cover every Board word", False, word=word,
                           missing=sorted(set(board) - scored), extra=sorted(scored - set(board)))
            self.covered += 1
            board.append(word)
            revision = r.revision
            if stop_when_over and r.status != "in_progress":
                break
        return self.client.load("practice")

    def find_bridge(self, tl: str, br: str, *, min_neighbours: int = 3, max_expansions: int = 4,
                    frontier: int = 20) -> list[str] | None:
        """Bidirectional best-first search for a chain of Links from tl to br.

        A full expansion scores one word against the whole vocabulary (about
        40 calls). Both ends are expanded first; if either has fewer than
        `min_neighbours` neighbours the pair is given up on at once. Next the
        two frontiers are probed against each other (about one call per word),
        and only then are further words expanded. Returns the chain's interior
        words, tl side first, or None.
        """
        side = {tl: "S", br: "T"}
        parent: dict[str, str | None] = {tl: None, br: None}
        queues: dict[str, list[str]] = {"S": [], "T": []}

        def path(w: str | None) -> list[str]:
            out = []
            while w is not None:
                out.append(w)
                w = parent[w]
            return out

        def visit(w: str, candidates: list[str]) -> tuple[list[str] | None, int]:
            s = side[w]
            scores = self.oracle.scores(w, candidates)
            near = sorted((x for x, v in scores.items() if v >= BRIDGE_MARGIN), key=lambda x: -scores[x])
            for x in near:
                if side.get(x, s) != s:
                    a, b = (w, x) if s == "S" else (x, w)
                    return [*reversed(path(a)), *path(b)][1:-1], len(near)
                if x not in side:
                    side[x], parent[x] = s, w
                    queues[s].append(x)
            return None, len(near)

        everything = [*self.vocab, tl, br]
        for end in (tl, br):
            bridge, n = visit(end, everything)
            print(f"  expand {end}: {n} neighbours")
            if bridge is not None:
                return bridge
            if n < min_neighbours:
                return None

        for w in queues["S"][:frontier]:
            bridge, _ = visit(w, queues["T"][:frontier])
            if bridge is not None:
                return bridge

        for i in range(max_expansions):
            s = "S" if i % 2 == 0 else "T"
            if not queues[s]:
                s = "T" if s == "S" else "S"
                if not queues[s]:
                    return None
            w = queues[s].pop(0)
            bridge, n = visit(w, everything)
            print(f"  expand {w} ({s}): {n} neighbours")
            if bridge is not None:
                return bridge
        return None

    def same_pair(self, name: str, before: GameState, after: GameState) -> bool:
        return self.check(
            name,
            (after.tl, after.br) == (before.tl, before.br)
            and after.session.round_id != before.session.round_id
            and after.session.revision == 0
            and after.session.status == "in_progress"
            and list(after.words) == [after.tl, after.br],
            pair=f"{after.tl}/{after.br}", round=after.session.round_id,
        )

    def run(self) -> bool:
        self.covered = 0
        game = self.client.load("practice")

        # A won round, via a chain found with the offline oracle. Some pairs
        # have an end with no neighbours in the vocabulary: skip to a new pair.
        tried = []
        for _ in range(MAX_PAIRS):
            print(f"practice pair {game.tl}/{game.br}, round {game.session.round_id}")
            tried.append(f"{game.tl}/{game.br}")
            bridge = self.find_bridge(game.tl, game.br)
            if bridge is not None or len(tried) == MAX_PAIRS or self.n > SEARCH_BUDGET:
                break
            game = self.client.new_practice(game.session.round_id)
        if not self.check("found a winning bridge with the oracle", bridge is not None,
                          bridge=bridge, pairs_tried=tried):
            return False
        won = self.place(game, bridge)
        self.check("round won", won.session.status == "won", status=won.session.status)
        self.check("won game still renders its Board",
                   list(won.words) == [game.tl, game.br, *bridge],
                   words=won.words, connections=len(won.connections))
        game = self.client.retry_practice(won.session.round_id)
        self.same_pair("retry after a won round replays the pair", won, game)

        # A lost round: fill the Board to the 50-word cap.
        filler = [w for w in self.vocab if w not in bridge]
        lost = self.place(game, filler)
        self.check("round lost at the Board cap", lost.session.status == "lost",
                   status=lost.session.status, board_words=len(lost.words))
        self.check("lost game still renders its Board", len(lost.words) == 50,
                   board_words=len(lost.words), connections=len(lost.connections))
        game = self.client.retry_practice(lost.session.round_id)
        self.same_pair("retry after a lost round replays the pair", lost, game)

        # 20 retries in a row, each after one Placement.
        ok = True
        for i in range(20):
            played = self.place(game, [filler[-1 - i]])
            nxt = self.client.retry_practice(played.session.round_id)
            ok &= (nxt.tl, nxt.br) == (game.tl, game.br) and nxt.session.round_id != played.session.round_id
            game = nxt
        self.check("retry works 20 times in a row", ok)
        self.check("connections cover every Board word",
                   not any(c["check"] == "connections cover every Board word" and not c["ok"]
                           for c in self.checks),
                   placements_checked=self.covered)

        # Leave a round with one Placement for the day-old check.
        game = self.place(game, [filler[0]])
        day_old = {"saved_at": datetime.now(UTC).isoformat(timespec="seconds"),
                   "jar": str(self.run_dir / "jar.json"), "round_id": game.session.round_id,
                   "tl": game.tl, "br": game.br}
        (self.run_dir / "day_old.json").write_text(json.dumps(day_old, indent=1))
        print(f"day-old round saved: {self.run_dir / 'day_old.json'}")
        return all(c["ok"] for c in self.checks)


def check_day_old(path: Path) -> bool:
    saved = json.loads(path.read_text())
    with LinxiconClient(Path(saved["jar"])) as client:
        before = client.load("practice")
        after = client.retry_practice(saved["round_id"])
    ok = ((after.tl, after.br) == (saved["tl"], saved["br"])
          and after.session.round_id != saved["round_id"]
          and after.session.revision == 0)
    age = datetime.now(UTC) - datetime.fromisoformat(saved["saved_at"])
    result = {"check": "retry works on a day-old round", "ok": ok, "age_hours": round(age.total_seconds() / 3600, 1),
              "round_still_current": before.session.round_id == saved["round_id"],
              "pair": f"{after.tl}/{after.br}"}
    print(f"[{'PASS' if ok else 'FAIL'}] {json.dumps(result)}")
    (path.parent / "day_old_result.json").write_text(json.dumps(result, indent=1))
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smoke-test the Linxicon adapter on Practice Games.")
    parser.add_argument("--runs", type=Path, default=Path("runs/smoke"))
    parser.add_argument("--seed", type=int, default=6550)
    parser.add_argument("--day-old", type=Path, metavar="FILE",
                        help="check retry on the round saved in FILE (day_old.json) instead")
    args = parser.parse_args(argv)

    if args.day_old:
        return 0 if check_day_old(args.day_old) else 1
    run_dir = args.runs / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    smoke = Smoke(run_dir, args.seed, args.runs / "oracle_cache.json")  # scores never change: share them
    try:
        ok = smoke.run()
    finally:
        (run_dir / "results.json").write_text(json.dumps(smoke.checks, indent=1, default=str))
        smoke.client.close()
    print(f"{'all checks passed' if ok else 'SOME CHECKS FAILED'}; results in {run_dir}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
