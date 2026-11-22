"""Lessons: a short list of general rules a Player writes for itself after each Game (docs/lessons-trial.md).

After a completed Game, a writer model reads the current Lessons (with ids and
counts) and a compact summary of that Game, and answers with edit operations,
never a rewritten list (ACE's "context collapse"; ExpeL's ADD/EDIT/UPVOTE/DOWNVOTE):
- `ADD` a lesson at count 2. A full book (CAP lessons) takes one only if it
  `replaces` a lowest-counted lesson;
- `EDIT` a lesson's rule and examples, +1;
- `UPVOTE` +1, `DOWNVOTE` −1; a lesson at 0 is removed.
Code applies them in order and refuses a bad one without touching the book. A
rule may not name this Game's words; up to 3 `examples` may (words only as
examples within a rule). The Player's prompt shows the rules and examples only.

The store is one JSONL line per completed Game, each holding the whole book
after that Game, so a frozen evaluation can load the book after any Game.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from linxicon_agent.agent.openrouter import OpenRouterClient
from linxicon_agent.env.rules import LINK_THRESHOLD
from linxicon_agent.trace.trace import stopped

CAP = 8
START_COUNT = 2
MAX_EXAMPLES = 3
MAX_RULE = 200
OPS = ("ADD", "EDIT", "UPVOTE", "DOWNVOTE")
EXAMPLE_RE = re.compile(r"[a-z]{3,15}")

WRITER = f"""You keep a short list of lessons for playing Linxicon, a word game.
In Linxicon a player connects a start word to a target word by placing words. A
placed word Links to a Board word when their Pair Score is at least
{LINK_THRESHOLD}. Fewer Placements to connect is better; 48 is the budget.

You get the current lessons (each with an id and a count) and a summary of the
game just played: each Placement, its outcome, and its best Pair Score against a
Board word. Learn what generalises to new games with different words.

Answer with operations on the list; never rewrite the whole list:
- ADD a new lesson (count starts at {START_COUNT}). The list holds at most {CAP}; when it
  is full, an ADD must name in `replaces` a lesson with the lowest count.
- EDIT a lesson's rule and examples when the game sharpens it (+1).
- UPVOTE a lesson the game supported (+1); DOWNVOTE one it contradicted (−1).
  A lesson at 0 is removed.
A rule states a general pattern about which kinds of words Link, in at most {MAX_RULE} characters.
It must not name this game's words; up to {MAX_EXAMPLES} `examples` may illustrate it, and
examples are single lowercase words of 3-15 letters (like "chaos"), never phrases or
scores. An operation that breaks these limits is refused. Leave unused fields empty
("" or []). Return no operations if the game taught nothing new."""

_OP_SCHEMA = {"type": "object", "additionalProperties": False,
              "properties": {"op": {"type": "string", "enum": list(OPS)},
                             "id": {"type": "string", "description": "The lesson's id (empty for ADD)"},
                             "rule": {"type": "string", "description": f"At most {MAX_RULE} characters"},
                             "examples": {"type": "array", "items": {
                                 "type": "string", "description": "A single lowercase word of 3-15 letters"}},
                             "replaces": {"type": "string", "description": "ADD to a full list: the id it replaces"}},
              "required": ["op", "id", "rule", "examples", "replaces"]}
SCHEMA = {"type": "object", "additionalProperties": False,
          "properties": {"ops": {"type": "array", "items": _OP_SCHEMA}}, "required": ["ops"]}


@dataclass(frozen=True)
class Lesson:
    id: str
    rule: str
    examples: tuple[str, ...]
    count: int


@dataclass
class LearnResult:
    applied: list[dict[str, Any]] = field(default_factory=list)
    refused: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    request_id: str | None = None


def render(lessons: tuple[Lesson, ...]) -> str:
    """The Player's prompt block: rules and examples, without ids or counts. Empty for no lessons."""
    if not lessons:
        return ""
    lines = [f"- {x.rule}" + (f" (e.g. {', '.join(x.examples)})" if x.examples else "") for x in lessons]
    return "Lessons from your past games (general patterns, not words to reuse):\n" + "\n".join(lines)


def game_words(events: list[dict[str, Any]]) -> set[str]:
    """The Game's start and target words and every placed word."""
    start = next(e for e in events if e["event"] == "game_start")
    return {start["tl"], start["br"]} | {e["word"] for e in events if e["event"] == "placement"}


def game_summary(events: list[dict[str, Any]]) -> dict[str, Any]:
    """What the writer reads: the result, then each Placement with its best Pair Score."""
    start = next(e for e in events if e["event"] == "game_start")
    end = next((e for e in events if e["event"] == "game_end"), None)
    placements = []
    for e in events:
        if e["event"] != "placement":
            continue
        if e["outcome"] == "refused":
            placements.append({"n": e["n"], "word": e["word"], "outcome": f"refused ({e['reason']})"})
            continue
        item = {"n": e["n"], "word": e["word"], "outcome": e["outcome"]}
        if e["scores"]:
            board_word, score = max(e["scores"], key=lambda x: x[1])
            item["best"] = {"board_word": board_word, "score": score, "clears_threshold": score >= LINK_THRESHOLD}
        placements.append(item)
    return {"start": start["tl"], "target": start["br"],
            "result": end["status"] if end else "stopped" if stopped(events) else "unfinished",
            "placements_used": end["placements_used"] if end else len(placements), "placements": placements}


class LessonBook:
    def __init__(self, lessons: tuple[Lesson, ...] = (), next_id: int = 1) -> None:
        self.lessons, self.next_id = lessons, next_id

    @property
    def sha256(self) -> str:
        return hashlib.sha256(json.dumps([asdict(x) for x in self.lessons]).encode()).hexdigest()

    @classmethod
    def load(cls, path: Path, *, after: int | None = None) -> LessonBook:
        """The book as it stood after the store's last Game, or after Game `after`."""
        lines = [json.loads(x) for x in path.read_text().splitlines() if x]
        if after is not None:
            lines = [x for x in lines if x["n"] == after]
            if not lines:
                raise ValueError(f"{path}: no line after Game {after}")
        if not lines:
            raise ValueError(f"{path}: no Lessons recorded")
        line = lines[-1]
        return cls(tuple(Lesson(x["id"], x["rule"], tuple(x["examples"]), x["count"]) for x in line["lessons"]),
                   line["next_id"])

    def _check_text(self, op: dict[str, Any], words: set[str]) -> str | None:
        if not 1 <= len(op["rule"]) <= MAX_RULE:
            return f"rule must be 1-{MAX_RULE} characters"
        if named := sorted(set(re.findall(r"[a-z]+", op["rule"].lower())) & words):
            return f"rule names this game's words: {', '.join(named)}"
        if len(op["examples"]) > MAX_EXAMPLES:
            return f"at most {MAX_EXAMPLES} examples"
        if not all(isinstance(w, str) and EXAMPLE_RE.fullmatch(w) for w in op["examples"]):
            return "examples must be words of 3-15 lowercase letters"
        return None

    def _apply_one(self, op: dict[str, Any], words: set[str]) -> tuple[dict[str, Any] | None, str | None]:
        """The applied op (an ADD gains its id), or the reason it is refused."""
        kind, ids = op["op"], [x.id for x in self.lessons]
        if kind not in OPS:
            return None, f"unknown op {kind}"
        if kind != "ADD" and op["id"] not in ids:
            return None, f"no lesson {op['id']}"
        if kind in ("ADD", "EDIT") and (reason := self._check_text(op, words)):
            return None, reason
        lessons = list(self.lessons)
        if kind == "ADD":
            if len(lessons) >= CAP:
                low = min(x.count for x in lessons)
                if op["replaces"] not in [x.id for x in lessons if x.count == low]:
                    return None, "full: replaces must name a lowest-counted lesson"
                lessons = [x for x in lessons if x.id != op["replaces"]]
            new_id = f"L{self.next_id}"
            self.next_id += 1
            lessons.append(Lesson(new_id, op["rule"], tuple(op["examples"]), START_COUNT))
            self.lessons = tuple(lessons)
            return op | {"id": new_id}, None
        i = ids.index(op["id"])
        old = lessons[i]
        if kind == "EDIT":
            lessons[i] = Lesson(old.id, op["rule"], tuple(op["examples"]), old.count + 1)
        else:
            lessons[i] = Lesson(old.id, old.rule, old.examples, old.count + (1 if kind == "UPVOTE" else -1))
        self.lessons = tuple(x for x in lessons if x.count > 0)
        return op, None

    def apply(self, ops: list[dict[str, Any]], *, game_words: set[str]) -> tuple[list[dict[str, Any]],
                                                                                list[dict[str, Any]]]:
        """Apply `ops` in order; the applied ones, and the refused ones with a reason."""
        applied, refused = [], []
        for op in ops:
            done, reason = self._apply_one(op, game_words)
            if done is not None:
                applied.append(done)
            else:
                refused.append(op | {"reason": reason})
        return applied, refused

    def learn(self, client: OpenRouterClient, events: list[dict[str, Any]]) -> LearnResult:
        """One writer call on a completed Game's Trace, and its ops applied. An unusable answer leaves
        the book unchanged; a failed request raises OpenRouterError."""
        state = {"lessons": [asdict(x) | {"examples": list(x.examples)} for x in self.lessons],
                 "game": game_summary(events)}
        completion = client.complete([{"role": "system", "content": WRITER},
                                      {"role": "user", "content": json.dumps(state)}], SCHEMA, name="lesson_ops")
        result = LearnResult(request_id=completion.usage.get("request_id"))
        try:
            if completion.finish_reason != "stop":
                raise ValueError(f"Incomplete output: {completion.finish_reason}")
            output = json.loads(completion.content)
            if not isinstance(output, dict) or set(output) != {"ops"} or not isinstance(output["ops"], list):
                raise ValueError("Expected an object with ops")
            keys = set(_OP_SCHEMA["properties"])
            if not all(isinstance(x, dict) and set(x) == keys and isinstance(x["examples"], list)
                       and all(isinstance(x[k], str) for k in keys - {"examples"}) for x in output["ops"]):
                raise ValueError("Each op needs op, id, rule, examples and replaces")
        except (ValueError, TypeError) as exc:
            result.error = str(exc)
            return result
        result.applied, result.refused = self.apply(output["ops"], game_words=game_words(events))
        return result


def write_lessons(path: Path, book: LessonBook, *, game: str, n: int, applied: list[dict[str, Any]],
                  refused: list[dict[str, Any]], error: str | None, request_id: str | None) -> None:
    """Append one Game's line: what changed, and the whole book after it."""
    line = {"game": game, "n": n, "request_id": request_id, "error": error, "applied": applied, "refused": refused,
            "lessons": [asdict(x) | {"examples": list(x.examples)} for x in book.lessons], "next_id": book.next_id}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(line) + "\n")
