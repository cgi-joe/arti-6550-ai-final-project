"""Statistics for the report (spec §7): Wilson intervals and paired comparisons as effect sizes with CIs."""

from __future__ import annotations

import math
import statistics
from collections.abc import Hashable, Mapping
from dataclasses import dataclass

Z = 1.959963984540054  # two-sided 95%


def wilson(k: int, n: int) -> tuple[float, float, float] | None:
    """Solve rate k/n with its Wilson 95% interval: (rate, low, high); None when n is 0."""
    if n == 0:
        return None
    p = k / n
    centre = (p + Z * Z / (2 * n)) / (1 + Z * Z / n)
    half = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n)) / (1 + Z * Z / n)
    return p, max(0.0, centre - half), min(1.0, centre + half)


@dataclass(frozen=True)
class Paired:
    """A − B on the units both played. `fewer`: units where A used fewer Placements (A did better)."""

    n: int
    fewer: int
    more: int
    tied: int
    mean_diff: float | None
    low: float | None  # 95% t-interval for the mean difference
    high: float | None
    p: float  # exact two-sided Wilcoxon signed-rank


def paired_placements(a: Mapping[Hashable, float], b: Mapping[Hashable, float]) -> Paired:
    """Placements per Game, A − B, paired on the units (Daily or pair) both Players have."""
    diffs = [a[u] - b[u] for u in a if u in b]
    n = len(diffs)
    mean = sum(diffs) / n if n else None
    low = high = None
    if n >= 2:
        half = t975(n - 1) * statistics.stdev(diffs) / math.sqrt(n)
        low, high = mean - half, mean + half
    return Paired(n, sum(d < 0 for d in diffs), sum(d > 0 for d in diffs), sum(d == 0 for d in diffs),
                  mean, low, high, wilcoxon(diffs))


def wilcoxon(diffs: list[float]) -> float:
    """Exact two-sided Wilcoxon signed-rank p: zero differences dropped, tied |differences| share their
    mean rank, and the null enumerates every sign pattern over those ranks."""
    d = sorted((abs(x), x > 0) for x in diffs if x != 0)
    if not d:
        return 1.0
    ranks: list[int] = []  # doubled, so mean ranks stay integers
    i = 0
    while i < len(d):
        j = i
        while j + 1 < len(d) and d[j + 1][0] == d[i][0]:
            j += 1
        ranks += [i + j + 2] * (j - i + 1)
        i = j + 1
    w_plus = sum(r for r, (_, positive) in zip(ranks, d) if positive)
    observed = min(w_plus, sum(ranks) - w_plus)
    counts = [1] + [0] * sum(ranks)  # counts[s]: sign patterns whose (doubled) W- is s
    for r in ranks:
        for s in range(len(counts) - 1, r - 1, -1):
            counts[s] += counts[s - r]
    return min(1.0, 2 * sum(counts[: observed + 1]) / 2 ** len(ranks))


def t975(df: int) -> float:
    """Student's t 97.5% quantile: tabled for df ≤ 4, a Cornish–Fisher expansion (error < 0.001) above."""
    if df <= 4:
        return (12.7062, 4.3027, 3.1824, 2.7764)[df - 1]
    z = Z
    return (z + (z**3 + z) / (4 * df) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df**2)
            + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * df**3)
            + (79 * z**9 + 776 * z**7 + 1482 * z**5 - 1920 * z**3 - 945 * z) / (92160 * df**4))


@dataclass(frozen=True)
class PairedSolves:
    """Solve rate, A − B, on the units both played."""

    n: int
    only_a: int  # units A solved and B didn't
    only_b: int
    diff: float | None
    low: float | None  # Newcombe's 95% interval for a difference of paired proportions
    high: float | None
    p: float  # exact two-sided McNemar (a sign test on the discordant units)


def paired_solves(a: Mapping[Hashable, bool], b: Mapping[Hashable, bool]) -> PairedSolves:
    shared = [u for u in a if u in b]
    n = len(shared)
    only_a = sum(a[u] and not b[u] for u in shared)
    only_b = sum(b[u] and not a[u] for u in shared)
    if not n:
        return PairedSolves(0, 0, 0, None, None, None, 1.0)
    both = sum(a[u] and b[u] for u in shared)
    neither = n - both - only_a - only_b
    diff = (only_a - only_b) / n
    # Newcombe (1998), method 10: built from each Player's Wilson interval, so it stays honest
    # when there are few or no discordant units (where the Wald interval collapses to a point).
    pa, la, ha = wilson(both + only_a, n)
    pb, lb, hb = wilson(both + only_b, n)
    denom = (both + only_a) * (only_b + neither) * (both + only_b) * (only_a + neither)
    phi = (both * neither - only_a * only_b) / math.sqrt(denom) if denom else 0.0
    low = diff - math.sqrt(max(0.0, (pa - la) ** 2 - 2 * phi * (pa - la) * (hb - pb) + (hb - pb) ** 2))
    high = diff + math.sqrt(max(0.0, (ha - pa) ** 2 - 2 * phi * (ha - pa) * (pb - lb) + (pb - lb) ** 2))
    m = only_a + only_b
    p = min(1.0, 2 * sum(math.comb(m, k) for k in range(min(only_a, only_b) + 1)) / 2**m)
    return PairedSolves(n, only_a, only_b, diff, low, high, p)


@dataclass(frozen=True)
class VarianceSplit:
    """How much of the spread in Placements is the model's sampling (within a pair) rather than pair difficulty."""

    within: float  # mean of the within-pair variances, over pairs played more than once
    total: float  # variance of every Game
    between: float | None  # variance of the pair means (None with one pair)
    sampling_share: float | None  # within / total


def variance_split(pairs: list[list[float]]) -> VarianceSplit | None:
    """Each pair's Placements per rep. None if no pair was played twice."""
    repeated = [ys for ys in pairs if len(ys) > 1]
    if not repeated:
        return None
    within = statistics.mean(statistics.variance(ys) for ys in repeated)
    total = statistics.variance([y for ys in pairs for y in ys])
    means = [statistics.mean(ys) for ys in pairs]
    return VarianceSplit(within, total, statistics.variance(means) if len(means) > 1 else None,
                         within / total if total else None)
