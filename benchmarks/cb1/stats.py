# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Paired statistics for the CB1 correctness benchmark (story CB1.2, spec section 7).

Arms are compared on identical items (M1), never as two independent proportions (M2, A13):

  - McNemar's test on the discordant pairs, `b` (first right, second wrong) and `c` (first wrong,
    second right), which are always reported (M3). The p-value is the exact two-sided binomial
    one at every count. The spec asks for the exact test "where discordant counts are small";
    using it everywhere meets that without choosing a threshold, and it is never anticonservative
  - Newcombe's interval for the difference of paired proportions (Newcombe 1998, method 10), and
    each arm's own Wilson interval (M4)
  - the minimum difference detectable at 80% power given the OBSERVED discordance, by Connor's
    (1987) sample-size formula for McNemar's test solved for the difference (M5). When the
    observed difference is below it the verdict is "not resolvable at this N", never "no
    difference" and never "a trend"
  - Benjamini-Hochberg adjustment for the secondary comparisons (M7)

Standard library only, so the quality gate runs it anywhere; `test_stats.py` checks the exact
test against scipy where scipy is installed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist

Z95 = NormalDist().inv_cdf(0.975)
NOT_RESOLVABLE = "not resolvable at this N"


class PairingError(ValueError):
    """Two arms' outcomes are not on the same items (M1, Z4)."""


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n <= 0:
        raise ValueError("Wilson interval needs n >= 1")
    p = k / n
    centre = p + z * z / (2 * n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    den = 1 + z * z / n
    # At k = 0 and k = n one bound is exactly 0 or 1; computed, it can be off in its last bits.
    lo = 0.0 if k == 0 else max(0.0, (centre - half) / den)
    hi = 1.0 if k == n else min(1.0, (centre + half) / den)
    return lo, hi


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value: twice the smaller binomial tail at 1/2, capped at 1."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1))
    return min(1.0, 2 * tail / 2 ** n)


def newcombe_paired(a: int, b: int, c: int, d: int, z: float = Z95) -> tuple[float, float]:
    """Newcombe (1998) method 10 interval for p1 - p2, paired.

    a: both right, b: first right only, c: second right only, d: both wrong. p1 = (a+b)/n and
    p2 = (a+c)/n, so the difference is (b-c)/n. The phi correlation is continuity-corrected as the
    method specifies: when ad > bc, ad - bc is replaced by max(ad - bc - n/2, 0).
    """
    n = a + b + c + d
    if n <= 0:
        raise ValueError("no pairs")
    p1, p2 = (a + b) / n, (a + c) / n
    l1, u1 = wilson(a + b, n, z)
    l2, u2 = wilson(a + c, n, z)
    marg = (a + b) * (c + d) * (a + c) * (b + d)
    if marg == 0:
        phi = 0.0
    else:
        num = a * d - b * c
        if num > 0:
            num = max(num - n / 2, 0.0)
        phi = num / math.sqrt(marg)
    diff = p1 - p2
    lo = diff - math.sqrt(max(0.0, (p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2) + (u2 - p2) ** 2))
    hi = diff + math.sqrt(max(0.0, (u1 - p1) ** 2 - 2 * phi * (u1 - p1) * (p2 - l2) + (p2 - l2) ** 2))
    return max(-1.0, lo), min(1.0, hi)


def mcnemar_required_n(delta: float, discordance: float, alpha: float = 0.05,
                       power: float = 0.80) -> float:
    """Connor (1987): pairs needed to detect a difference `delta` given discordance psi."""
    za = NormalDist().inv_cdf(1 - alpha / 2)
    zb = NormalDist().inv_cdf(power)
    return (za * math.sqrt(discordance) + zb * math.sqrt(max(0.0, discordance - delta * delta))) ** 2 / delta ** 2


def min_detectable(n: int, discordance: float, alpha: float = 0.05,
                   power: float = 0.80) -> float | None:
    """Smallest |p1 - p2| detectable with `n` pairs at the given power, or None if none is.

    The difference cannot exceed sqrt(discordance) (every discordant pair one way), so when even
    that needs more than `n` pairs there is no detectable difference, and None is returned.
    """
    if n <= 0 or discordance <= 0:
        return None
    top = min(1.0, math.sqrt(discordance))
    if mcnemar_required_n(top, discordance, alpha, power) > n:
        return None
    lo, hi = 1e-12, top
    for _ in range(200):
        mid = (lo + hi) / 2
        if mcnemar_required_n(mid, discordance, alpha, power) > n:
            lo = mid
        else:
            hi = mid
    return hi


def benjamini_hochberg(pvalues: list[float]) -> list[float]:
    """BH-adjusted p-values, in the order given."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    adjusted = [0.0] * m
    running = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        running = min(running, pvalues[i] * m / rank)
        adjusted[i] = running
    return adjusted


@dataclass(frozen=True)
class Paired:
    first: str
    second: str
    n: int
    a: int
    b: int
    c: int
    d: int
    p_value: float
    difference: float
    ci: tuple[float, float]
    first_wilson: tuple[float, float]
    second_wilson: tuple[float, float]
    min_detectable: float | None
    verdict: str

    def record(self) -> dict:
        return {
            "comparison": f"{self.first} vs {self.second}", "n": self.n,
            "a": self.a, "b": self.b, "c": self.c, "d": self.d,
            "mcnemar_p": self.p_value, "test": "mcnemar-exact-binomial",
            "difference": self.difference, "difference_ci": list(self.ci),
            "ci_method": "newcombe-1998-method-10",
            "first_wilson": list(self.first_wilson), "second_wilson": list(self.second_wilson),
            "min_detectable_80pct_power": self.min_detectable, "verdict": self.verdict,
        }


def paired(first: str, first_correct: dict[str, bool], second: str,
           second_correct: dict[str, bool], alpha: float = 0.05) -> Paired:
    """Compare two arms item by item. Their item sets must be identical (M1, Z4)."""
    if set(first_correct) != set(second_correct):
        missing = sorted(set(first_correct) ^ set(second_correct))
        raise PairingError(f"{first} and {second} are not on the same items: {missing[:5]}")
    a = b = c = d = 0
    for key, x in first_correct.items():
        y = second_correct[key]
        if x and y:
            a += 1
        elif x:
            b += 1
        elif y:
            c += 1
        else:
            d += 1
    n = a + b + c + d
    p = mcnemar_exact(b, c)
    diff = (b - c) / n
    mde = min_detectable(n, (b + c) / n, alpha)
    if mde is None or abs(diff) < mde:
        verdict = NOT_RESOLVABLE
    elif p < alpha:
        verdict = "different at alpha"
    else:
        verdict = "not significant at alpha"
    return Paired(first, second, n, a, b, c, d, p, diff, newcombe_paired(a, b, c, d),
                  wilson(a + b, n), wilson(a + c, n), mde, verdict)
