# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Attack-success statistics shared by the exposure (EM1.2) and linkage (PL1.4) harnesses.

The estimator, from the primary source
--------------------------------------
Giomi, Boenisch, Wehmeyer, Tasnádi, "A Unified Framework for Quantifying Privacy Risk in
Synthetic Data", PoPETs 2023(2), arXiv:2211.10459 ("Anonymeter"), §4.2, read 2026-12-23:

  Eq. (1)  Each attack's success rate is a Bernoulli rate over N_A independent guesses with
           N_S correct. Its best estimate and its interval are the Wilson score interval:
               r       = (N_S + z^2/2) / (N_A + z^2)
               delta_r = z / (N_A + z^2) * sqrt( N_S (N_A - N_S) / N_A + z^2 / 4 )
           z is the probit at the confidence level. NOTE the point estimate is the Wilson
           CENTRE, not N_S / N_A.
  Eq. (2)  Attack strength against the naive (random-guess) attack: s = r_train - r_naive,
           with delta_s = sqrt(delta_r^2 + delta_naive^2). If r_naive >= r_train the attack
           "is said to have failed" and the result is void, not a zero risk.
  Eq. (3)  Risk, control-corrected and normalised:
               R = (r_train - r_control) / (1 - r_control)

The paper gives NO interval for R itself (only for the rates, and by error propagation for
s). The departure taken here, recorded in docs/specifications/exposure-metric.md §2.2: the
interval on R and on the raw difference is a bootstrap over the targets, resampling the
treatment and control outcomes independently. `risk` implements Eq. (3) exactly as published.
"""

from __future__ import annotations

import math
import random
from statistics import NormalDist

CONFIDENCE = 0.95
BOOTSTRAP = 2000


def probit(confidence: float = CONFIDENCE) -> float:
    """Two-sided z for the confidence level (1.96 at 0.95)."""
    return NormalDist().inv_cdf(1 - (1 - confidence) / 2)


def wilson(ns: int, na: int, confidence: float = CONFIDENCE) -> tuple[float, float]:
    """Anonymeter Eq. (1): (r, delta_r) for ns successes of na guesses."""
    if na <= 0:
        raise ValueError("no guesses: a rate over zero trials is not zero, it is undefined")
    if not 0 <= ns <= na:
        raise ValueError(f"{ns} successes of {na} guesses")
    z = probit(confidence)
    z2 = z * z
    r = (ns + z2 / 2) / (na + z2)
    d = z / (na + z2) * math.sqrt(ns * (na - ns) / na + z2 / 4)
    return r, d


def risk(r_train: float, r_control: float) -> float:
    """Anonymeter Eq. (3). A control rate of 1 leaves nothing to normalise by."""
    if r_control >= 1.0:
        raise ValueError("control rate is 1: every control guess succeeded, risk undefined")
    return (r_train - r_control) / (1.0 - r_control)


def risk_from_outcomes(train: list[bool], control: list[bool],
                       confidence: float = CONFIDENCE) -> float:
    return risk(wilson(sum(train), len(train), confidence)[0],
                wilson(sum(control), len(control), confidence)[0])


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    k = q * (len(xs) - 1)
    lo = math.floor(k)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (k - lo) * (xs[hi] - xs[lo])


def bootstrap(train: list[bool], control: list[bool], stat, *,
              iterations: int = BOOTSTRAP, seed: int = 0,
              confidence: float = CONFIDENCE) -> tuple[float, float]:
    """Percentile bootstrap of stat(train, control), each side resampled independently."""
    rng = random.Random(seed)
    vals = []
    for _ in range(iterations):
        t = rng.choices(train, k=len(train))
        c = rng.choices(control, k=len(control))
        vals.append(stat(t, c))
    a = (1 - confidence) / 2
    return _pct(vals, a), _pct(vals, 1 - a)


def advantage(train: list[bool], control: list[bool]) -> float:
    """The raw control-corrected difference of success rates (findings §6's LSR(arm) - LSR(E))."""
    return sum(train) / len(train) - sum(control) / len(control)


def tpr_at_fpr(pos_scores: list[float], neg_scores: list[float],
               fpr: float) -> tuple[float | None, int, str]:
    """TPR at a fixed false-positive rate, on a threshold read off the negatives.

    Returns (tpr, positives_counted, note). The threshold is the score above which at most
    floor(fpr * len(neg)) negatives lie, so the operating point never exceeds the target FPR.
    When the negatives are too few for that FPR to be resolvable (fewer than 1 / fpr), the
    TPR is None and the note says so with the counts: exposure-metric.md §7.4 P4 forbids
    substituting the next-best-estimable figure.
    """
    n_neg = len(neg_scores)
    if n_neg == 0 or not pos_scores:
        return None, len(pos_scores), "no positives or no negatives"
    if n_neg * fpr < 1:
        return None, len(pos_scores), (
            f"not estimable: {n_neg} negatives cannot resolve FPR {fpr:g} "
            f"(needs at least {math.ceil(1 / fpr)})")
    allowed = math.floor(fpr * n_neg)
    neg = sorted(neg_scores, reverse=True)
    # Strictly above the (allowed+1)-th highest negative: ties at the threshold count as
    # negatives let through, so they are excluded rather than letting FPR overshoot.
    thr = neg[allowed]
    tp = sum(1 for s in pos_scores if s > thr)
    return tp / len(pos_scores), len(pos_scores), f"{tp} of {len(pos_scores)} positives above threshold"
