"""An agent Player's settings → its Agent, shared by run-daily and run-trial.

A Player's settings are a TOML table: `generator` (a, b, c, J, or the trial-only
N and P, which use the local scorer, docs/local-scorer.md), optional `shortlist`
(for N: how many local-scorer words its prompt suggests each turn), optional
`lam` and `tau` (V's λ and τ, for (c), (J) and (N)), optional `calibration` (for (J): the path
of a calibration map in place of the shipped one, e.g. `refit-calibration`'s), optional `model` (an OpenRouter
model id in place of the config's) and `reasoning_effort` (low, medium or high;
without it reasoning is off), an optional `nudge` (a tip its prompt shows on
Stuck turns, see `prompts.NUDGES`), optional `lessons_writer` and
`lessons_writer_effort` (the model that writes its Lessons under run-trial
`--lessons learn`, and that model's reasoning effort; default: the Player's own
model and effort) and, in the Roster config, `kb` (its Knowledge Base condition,
see `open_kb`).
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from contextlib import ExitStack, contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx

from linxicon_agent.agent.loop import Agent
from linxicon_agent.agent.openrouter import OpenRouterClient
from linxicon_agent.agent.prompts import NUDGES
from linxicon_agent.agent.value import LAMBDA, TAU
from linxicon_agent.jev.calibration import CalibrationMap
from linxicon_agent.jev.client import MODEL as JEV_MODEL
from linxicon_agent.jev.client import JevClient
from linxicon_agent.jev.fit import map_path
from linxicon_agent.kb.store import KnowledgeBase
from linxicon_agent.local.scorer import LocalScorer
from linxicon_agent.runner.spend import SpendGuard

SETTINGS = {"generator", "lam", "tau", "shortlist", "calibration", "kb", "model", "reasoning_effort", "nudge",
            "lessons_writer", "lessons_writer_effort"}
LESSONS_SETTINGS = ("lessons_writer", "lessons_writer_effort")  # trial-only: the Roster has no Lessons
REASONING_EFFORTS = ("low", "medium", "high")
GENERATORS = ("a", "b", "c", "J", "N", "P")
PRACTICE_KB = ("practice-frozen", "practice-daily")  # start from Warm-up Checkpoint 25 (see run_train)
PRACTICE_CHECKPOINT = 25


def checkpoint_path(runs: Path, generator: str, n: int = PRACTICE_CHECKPOINT) -> Path:
    """Warm-up Checkpoint n of the (c) or (J) trainer (see run_train)."""
    return runs / "practice-train" / generator / "checkpoints" / f"{n}.jsonl"


def check(settings: Mapping[str, Any]) -> None:
    """Raise ValueError on a setting that would otherwise be silently ignored, e.g. a misspelt `tau`."""
    if unknown := set(settings) - SETTINGS:
        raise ValueError(f"unknown Player settings: {', '.join(sorted(unknown))}")
    if settings.get("generator") not in GENERATORS:
        raise ValueError(f"generator must be a, b, c, J, N or P, not {settings.get('generator')!r}")
    if "shortlist" in settings:
        if settings["generator"] != "N":
            raise ValueError("shortlist is for generator N")
        if type(settings["shortlist"]) is not int or not 1 <= settings["shortlist"] <= 50:
            raise ValueError(f"shortlist must be a whole number from 1 to 50, not {settings['shortlist']!r}")
    if "calibration" in settings:
        if settings["generator"] != "J":
            raise ValueError("calibration is for generator J")
        path = settings["calibration"]
        if not (isinstance(path, str) and Path(path).is_file()):
            raise ValueError(f"calibration must be the path of a calibration map, not {path!r}")
        if (model := CalibrationMap.load(Path(path)).model) != JEV_MODEL:
            raise ValueError(f"calibration map {path} is for {model}, not {JEV_MODEL}")
    if "model" in settings and not (isinstance(settings["model"], str) and settings["model"]):
        raise ValueError(f"model must be an OpenRouter model id, not {settings['model']!r}")
    if "reasoning_effort" in settings and settings["reasoning_effort"] not in REASONING_EFFORTS:
        raise ValueError(f"reasoning_effort must be low, medium or high, not {settings['reasoning_effort']!r}")
    writer = settings.get("lessons_writer")
    if "lessons_writer" in settings and not (isinstance(writer, str) and writer):
        raise ValueError(f"lessons_writer must be an OpenRouter model id, not {settings['lessons_writer']!r}")
    if "lessons_writer_effort" in settings and settings["lessons_writer_effort"] not in REASONING_EFFORTS:
        raise ValueError("lessons_writer_effort must be low, medium or high, "
                         f"not {settings['lessons_writer_effort']!r}")
    if "nudge" in settings and settings["nudge"] not in tuple(NUDGES):  # a TOML list or table isn't hashable
        raise ValueError(f"nudge must be {', '.join(sorted(NUDGES))}, not {settings['nudge']!r}")


def calibration_map(settings: Mapping[str, Any]) -> CalibrationMap:
    """(J)'s calibration map: the Player's `calibration` if it names one, else the shipped map."""
    return CalibrationMap.load(Path(settings["calibration"]) if "calibration" in settings else map_path())


def manifest_fields(settings: Mapping[str, Any]) -> dict[str, Any]:
    """The settings as the run manifest records them; (J) adds its calibration map's SHA-256, (N) and (P)
    the local scorer's map."""
    fields = dict(settings)
    if settings["generator"] == "J":
        fields["calibration_sha256"] = calibration_map(settings).sha256
    if settings["generator"] in ("N", "P"):
        fields["local_map_sha256"] = LocalScorer.shared().map.sha256
    return fields


def waits_for_checkpoint(condition: str, own: Path, checkpoint: Path) -> bool:
    """Whether a Practice-KB Player can't play yet: no Checkpoint, and for `practice-daily` no copy of its own."""
    return condition in PRACTICE_KB and not checkpoint.exists() and not (condition == "practice-daily" and own.exists())


def open_kb(condition: str, own: Path, *, before: date | None = None,
            checkpoint: Path | None = None) -> KnowledgeBase:
    """A Player's Knowledge Base. `own` is the Player's own file; `condition` is one of
    - `none`: off;
    - `daily-learned`: `own`, read and written;
    - `practice-frozen`: a read-only view of `checkpoint`, Warm-up Checkpoint 25;
    - `practice-daily`: `own`, first copied from `checkpoint` if it doesn't exist yet;
    - `ro:<path>`: a read-only view of `path` (a Warm-up Checkpoint or a Roster KB);
    - `fork:<path>`: `own`, first copied from `path` if it doesn't exist yet.
    `<path>@YYYY-MM-DD` takes `path` as it stood after that day: later Daily lines are left out.
    `before` is the date filter (a Daily on that day sees only earlier Daily lines)."""
    kind, _, source = condition.partition(":")
    if condition == "none":
        return KnowledgeBase.off()
    if condition == "daily-learned":
        return KnowledgeBase.open(own, before=before, writable=True)
    if condition in PRACTICE_KB:
        if condition == "practice-daily" and own.exists():
            return KnowledgeBase.open(own, before=before, writable=True)
        if checkpoint is None or not checkpoint.is_file():
            raise ValueError(f"{condition}: no Warm-up Checkpoint at {checkpoint}")
        if condition == "practice-frozen":
            return KnowledgeBase.open(checkpoint, before=before)
        return KnowledgeBase.fork(checkpoint, own, before=before)
    if kind in ("ro", "fork") and source:
        as_of_before = None  # `@day`: Daily lines from the next day on are left out
        if m := re.fullmatch(r"(.+)@(\d{4}-\d{2}-\d{2})", source):
            source, as_of_before = m[1], date.fromisoformat(m[2]) + timedelta(days=1)
        if not Path(source).is_file():
            raise ValueError(f"no Knowledge Base at {source}")
        if kind == "ro":
            return KnowledgeBase.open(Path(source), before=min(filter(None, (before, as_of_before)), default=None))
        if own.exists():
            return KnowledgeBase.open(own, before=before, writable=True)
        return KnowledgeBase.fork(Path(source), own, before=before, copy_before=as_of_before)
    raise ValueError(f"unknown Knowledge Base condition {condition!r}")


def lessons_writer(settings: Mapping[str, Any], model: str) -> tuple[str, str | None]:
    """The model that writes the Player's Lessons and its reasoning effort: the Player's own unless
    `lessons_writer` names another (whose effort is then `lessons_writer_effort`, else off)."""
    if "lessons_writer" in settings:
        return settings["lessons_writer"], settings.get("lessons_writer_effort")
    return settings.get("model", model), settings.get("lessons_writer_effort", settings.get("reasoning_effort"))


@contextmanager
def agent(settings: Mapping[str, Any], *, model: str, guard: SpendGuard, tags: Mapping[str, Any],
          kb: KnowledgeBase, openrouter_transport: httpx.BaseTransport | None = None,
          jev_transport: httpx.BaseTransport | None = None) -> Iterator[Agent]:
    """The Player's Agent, with its OpenRouter (and for (J), Jev) client open, on the Player's own
    `model` if it names one. Every call goes through `guard` and into the ledger with `tags`."""
    hooks: dict[str, Any] = {"before_call": guard.before_call,
                             "on_usage": lambda usage: guard.record(usage, **tags)}
    with ExitStack() as stack:
        llm = stack.enter_context(OpenRouterClient(model=settings.get("model", model),
                                                   reasoning_effort=settings.get("reasoning_effort"),
                                                   transport=openrouter_transport, **hooks))
        jev = calibration = None
        if settings["generator"] == "J":
            jev = stack.enter_context(JevClient(transport=jev_transport, **hooks))
            calibration = calibration_map(settings)
        local = LocalScorer.shared() if settings["generator"] in ("N", "P") else None
        yield Agent(llm, generator=settings["generator"], kb=kb, jev=jev, calibration=calibration,
                    lam=settings.get("lam", LAMBDA), tau=settings.get("tau", TAU), nudge=settings.get("nudge"),
                    local=local, shortlist=settings.get("shortlist"))
