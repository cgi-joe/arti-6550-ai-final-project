"""Shared rules card and human-visible Board state (spec §5)."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from linxicon_agent.env.environment import Observation


RULES = """Play Linxicon by connecting the start word to the target through Links.
A Pair Score of at least 0.3995 can form a Link. Each word keeps its top 5
Links; stronger new Links can evict old ones. Valid words with no Links stay
on the Board. Links may reflect synonyms, kind-of, part/member, shared topic,
strong association, or WordNet senses. Use English words of 3–15 lowercase
letters. Refused words still cost a Placement. Never repeat a Board word or
a previously Refused word. Aim to bridge the Anchor Pair or move one side
toward the other. Return only the requested JSON, without reasoning."""


def board_state(obs: Observation) -> dict[str, Any]:
    adjacent: dict[str, set[str]] = {w: set() for w in obs.board}
    for link in obs.links:
        adjacent[link.a].add(link.b)
        adjacent[link.b].add(link.a)

    def side(root: str) -> list[str]:
        found, pending = {root}, [root]
        while pending:
            for word in adjacent[pending.pop()]:
                if word not in found:
                    found.add(word)
                    pending.append(word)
        return [w for w in obs.board if w in found]

    start, target = side(obs.tl), side(obs.br)
    return {"start_side": start, "target_side": target,
            "floating": [w for w in obs.board if w not in start and w not in target],
            "links": [asdict(x) for x in obs.links],
            "placements_used": obs.placements_used, "placements_left": obs.placements_left,
            "dont_repeat": list(dict.fromkeys([*obs.board, *(p.word for p in obs.placements)])),
            "near_misses": [
                {"word": p.word, "board_word": w, "score": score}
                for p in obs.placements if p.outcome == "unlinked" and p.scores
                for w, score in [max(p.scores, key=lambda pair: pair[1])]
            ]}


def ranked_anchors(obs: Observation, state: dict[str, Any]) -> list[dict[str, Any]]:
    scores = {frozenset((p.word, w)): score for p in obs.placements for w, score in p.scores}
    pairs = [{"start": s, "target": t, "score": scores.get(frozenset((s, t)))}
             for s in state["start_side"] for t in state["target_side"]]
    return sorted(pairs, key=lambda pair: -(pair["score"] if pair["score"] is not None else -1))


def output_schema(generator: str) -> dict[str, Any]:
    count = 1 if generator == "a" else 10
    properties: dict[str, Any] = {"candidates": {
        "type": "array", "minItems": count, "maxItems": count,
        "items": {"type": "object", "additionalProperties": False,
                  "properties": {"word": {"type": "string"}, "intended_links": {
                      "type": "array", "items": {"type": "string"}}},
                  "required": ["word", "intended_links"]},
    }}
    if generator == "b":
        properties["pick"] = {"type": "string", "description": "The word you choose from candidates"}
    return {"type": "object", "additionalProperties": False,
            "properties": properties, "required": list(properties)}


def messages(state: dict[str, Any], generator: str) -> list[dict[str, str]]:
    instruction = ("Propose 1 Candidate." if generator == "a" else
                   "Propose 10 Candidates and choose one by putting its word in pick.")
    return [{"role": "system", "content": RULES},
            {"role": "user", "content": json.dumps(state) + "\n" + instruction
             + " Include intended_links (Board words) for every Candidate."}]
