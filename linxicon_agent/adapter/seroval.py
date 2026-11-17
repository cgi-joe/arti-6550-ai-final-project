"""Just enough seroval to talk to Linxicon's server functions.

Requests: arguments are serialised as seroval JSON nodes (`toJSONAsync`). Only
the flat shapes Linxicon takes are supported: strings, ints, bools, lists and
dicts of those.

Responses and the server-rendered page state are seroval JS literals, e.g.
`$R[0]={kind:"updated",revision:1,acceptedWord:$R[1]={...},ok:!0}`. This module
parses that subset of JavaScript into Python values and fails loudly on
anything outside it, so a format change surfaces as an error, not bad data.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


class SerovalError(Exception):
    """The input is outside the supported seroval subset."""


@dataclass(frozen=True)
class JSError:
    """A serialised JavaScript `Error`, as returned by a failing server function."""

    message: str
    extra: dict[str, Any] = field(default_factory=dict)


# --- encoding -------------------------------------------------------------

_SAFE_STRING = re.compile(r"[A-Za-z0-9 _.:\-]*")
_TRUE, _FALSE = 2, 3  # SerovalConstant


def encode_args(*args: Any) -> str:
    """Serialise server-function arguments to the seroval JSON request body."""
    ids = iter(range(1 << 30))

    def node(value: Any) -> dict[str, Any]:
        if isinstance(value, bool):
            return {"t": 2, "s": _TRUE if value else _FALSE}
        if isinstance(value, int):
            return {"t": 0, "s": value}
        if isinstance(value, str):
            # seroval escapes some characters; we only ever send words, ids and keys.
            if not _SAFE_STRING.fullmatch(value):
                raise SerovalError(f"refusing to encode string with unsupported characters: {value!r}")
            return {"t": 1, "s": value}
        if isinstance(value, list):
            i = next(ids)
            return {"t": 9, "i": i, "a": [node(v) for v in value], "o": 0}
        if isinstance(value, dict):
            i = next(ids)
            return {
                "t": 10,
                "i": i,
                "p": {"k": list(value), "v": [node(v) for v in value.values()]},
                "o": 0,
            }
        raise SerovalError(f"cannot encode {type(value).__name__}")

    return json.dumps({"t": node(list(args)), "f": 127, "m": []}, separators=(",", ":"))


# --- decoding -------------------------------------------------------------

_NUMBER = re.compile(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
_REF = re.compile(r"\$R\[(\d+)\]")
_ESCAPES = {'"': '"', "'": "'", "\\": "\\", "/": "/", "n": "\n", "t": "\t", "r": "\r",
            "b": "\b", "f": "\f", "v": "\v", "0": "\0"}


class _Parser:
    def __init__(self, src: str, pos: int = 0) -> None:
        self.src = src
        self.pos = pos
        self.refs: dict[int, Any] = {}

    def fail(self, what: str) -> SerovalError:
        snippet = self.src[self.pos : self.pos + 40]
        return SerovalError(f"{what} at offset {self.pos}: {snippet!r}")

    def peek(self, s: str) -> bool:
        return self.src.startswith(s, self.pos)

    def eat(self, s: str) -> None:
        if not self.peek(s):
            raise self.fail(f"expected {s!r}")
        self.pos += len(s)

    def value(self) -> Any:
        if m := _REF.match(self.src, self.pos):
            self.pos = m.end()
            index = int(m.group(1))
            if self.peek("="):
                self.pos += 1
                self.refs[index] = v = self.value()
                return v
            if index not in self.refs:
                raise self.fail(f"reference to undefined $R[{index}]")
            return self.refs[index]
        c = self.src[self.pos : self.pos + 1]
        if c == "{":
            return self.obj()
        if c == "[":
            return self.arr()
        if c in "\"'":
            return self.string()
        for literal, v in (("!0", True), ("!1", False), ("null", None), ("void 0", None),
                           ("1/0", float("inf")), ("-1/0", float("-inf")), ("0/0", float("nan"))):
            if self.peek(literal) and not _NUMBER.match(self.src, self.pos + len(literal)):
                self.pos += len(literal)
                return v
        if self.peek("new Date("):
            self.pos += len("new Date(")
            stamp = self.string()
            self.eat(")")
            return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if self.peek("new Error("):
            self.pos += len("new Error(")
            message = self.string()
            self.eat(")")
            return JSError(message)
        if self.peek("Object.assign("):
            self.pos += len("Object.assign(")
            target = self.value()
            self.eat(",")
            props = self.value()
            self.eat(")")
            if isinstance(target, JSError):
                return JSError(target.message, props)
            raise self.fail("unsupported Object.assign target")
        if m := _NUMBER.match(self.src, self.pos):
            self.pos = m.end()
            text = m.group(0)
            return float(text) if any(ch in text for ch in ".eE") else int(text)
        raise self.fail("unsupported value")

    def obj(self) -> dict[str, Any]:
        self.eat("{")
        out: dict[str, Any] = {}
        while not self.peek("}"):
            if self.src[self.pos : self.pos + 1] in "\"'":
                key = self.string()
            elif m := _IDENT.match(self.src, self.pos) or _NUMBER.match(self.src, self.pos):
                key = m.group(0)
                self.pos = m.end()
            else:
                raise self.fail("expected object key")
            self.eat(":")
            out[key] = self.value()
            if not self.peek("}"):
                self.eat(",")
        self.eat("}")
        return out

    def arr(self) -> list[Any]:
        self.eat("[")
        out: list[Any] = []
        while not self.peek("]"):
            out.append(self.value())
            if not self.peek("]"):
                self.eat(",")
        self.eat("]")
        return out

    def string(self) -> str:
        quote = self.src[self.pos]
        self.pos += 1
        chars: list[str] = []
        while True:
            if self.pos >= len(self.src):
                raise self.fail("unterminated string")
            c = self.src[self.pos]
            if c == quote:
                self.pos += 1
                return "".join(chars)
            if c != "\\":
                chars.append(c)
                self.pos += 1
                continue
            e = self.src[self.pos + 1 : self.pos + 2]
            if e in _ESCAPES:
                chars.append(_ESCAPES[e])
                self.pos += 2
            elif e == "x":
                chars.append(chr(int(self.src[self.pos + 2 : self.pos + 4], 16)))
                self.pos += 4
            elif e == "u" and self.src[self.pos + 2 : self.pos + 3] == "{":
                end = self.src.index("}", self.pos)
                chars.append(chr(int(self.src[self.pos + 3 : end], 16)))
                self.pos = end + 1
            elif e == "u":
                chars.append(chr(int(self.src[self.pos + 2 : self.pos + 6], 16)))
                self.pos += 6
            else:
                raise self.fail(f"unsupported escape \\{e}")


def parse_literal(src: str) -> Any:
    """Parse one complete seroval JS literal."""
    p = _Parser(src)
    v = p.value()
    if p.pos != len(src):
        raise p.fail("trailing input")
    return v


_RESPONSE_VALUE = re.compile(r'\(\$R=>\$R\[0\]=')
_RESPONSE_VOID = re.compile(r'^\(\(self\.\$R=self\.\$R\|\|\{\}\)\["server-fn:\d+"\]=\[\],void 0\)$')
_CHUNK_PREFIX = re.compile(r"^;0x[0-9a-fA-F]+;")


def decode_response(body: str) -> Any:
    """Decode a server-function response body to its return value.

    A thrown server error decodes to a `JSError`; the caller decides to raise.
    """
    body = _CHUNK_PREFIX.sub("", body.strip(), count=1)
    if _RESPONSE_VOID.match(body):
        return None
    m = _RESPONSE_VALUE.search(body)
    if not m:
        raise SerovalError(f"unrecognised server-function response: {body[:80]!r}")
    p = _Parser(body, m.end())
    v = p.value()
    if not body.startswith(')($R["server-fn:', p.pos):
        raise p.fail("unexpected input after response value")
    return v


_PAGE_STATE = re.compile(r"\$R\[\d+\]=\{gameId:")


def extract_page_state(html: str) -> dict[str, Any]:
    """Extract the game state object hydrated into a `/play/...` page."""
    matches = list(_PAGE_STATE.finditer(html))
    if len(matches) != 1:
        raise SerovalError(f"expected one game state in the page, found {len(matches)}")
    p = _Parser(html, matches[0].start())
    state = p.value()
    if not isinstance(state, dict):
        raise SerovalError("page game state is not an object")
    return state
