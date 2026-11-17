"""Candidate value V shared by generators (c) and (J) (spec §5, issue #9)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from math import prod

LAMBDA = 0.5
TAU = 0.25


def side_p(p: Mapping[str, float], side: Iterable[str]) -> tuple[float, float]:
    """(P, m) for one Side: the chance of at least one Link, and the best single Link."""
    values = [p[w] for w in side]
    return 1 - prod(1 - v for v in values), max(values, default=0.0)


def value(p_s: float, p_t: float, m_s: float, m_t: float, lam: float = LAMBDA) -> float:
    """V = P_S·P_T + λ(P_S·m_T + P_T·m_S)."""
    return p_s * p_t + lam * (p_s * m_t + p_t * m_s)
