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

# Nudges: a Player's opt-in `nudge` setting adds its tip to the Board state on Stuck turns only.
# A tip states general word knowledge any human player has, never anything learned from the Oracle.
NUDGES = {"generic-verbs": "Everyday verbs with many meanings (like set or take) can Link to many words; "
                           "consider some."}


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
    if generator == "c":
        item = properties["candidates"]["items"]
        for key, side in (("p_start", "Start Side"), ("p_target", "Target Side")):
            item["properties"][key] = {"type": "number", "description":
                                       f"Probability that this word Links to at least one {side} word"}
            item["required"].append(key)
    if generator == "b":
        properties["pick"] = {"type": "string", "description": "The word you choose from candidates"}
    return {"type": "object", "additionalProperties": False,
            "properties": properties, "required": list(properties)}


def messages(state: dict[str, Any], generator: str, lessons: str = "") -> list[dict[str, str]]:
    """`lessons`: a Lessons block (`kb.lessons.render`) that follows the rules card; empty for none."""
    instruction = {"a": "Propose 1 Candidate.",
                   "b": "Propose 10 Candidates and choose one by putting its word in pick.",
                   "c": "Propose 10 Candidates. For each, give p_start and p_target: the probability that it Links "
                         "to at least one Start Side word, and to at least one Target Side word.",
                   "J": "Propose 10 Candidates.",
                   "N": "Propose 10 Candidates."}[generator]
    return [{"role": "system", "content": RULES + (f"\n\n{lessons}" if lessons else "")},
            {"role": "user", "content": json.dumps(state) + "\n" + instruction
             + " Include intended_links (Board words) for every Candidate."}]
