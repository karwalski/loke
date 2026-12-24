# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for benchmarks/cb1/stats.py (story CB1.2, spec section 7).

Run: python3 -m unittest benchmarks.cb1.test_stats   (the quality gate runs it)

Expected values are worked by hand in the comments, and the exact McNemar test is also checked
against scipy.stats.binomtest where scipy is installed.
"""

from __future__ import annotations

import math
import unittest

from benchmarks.cb1 import stats


class McNemarTest(unittest.TestCase):
    def test_no_discordant_pairs_is_p_one(self):
        self.assertEqual(stats.mcnemar_exact(0, 0), 1.0)

    def test_exact_binomial_by_hand(self):
        # n = 7, min(b, c) = 1: (C(7,0) + C(7,1)) / 2^7 = 8/128, doubled = 0.125
        self.assertAlmostEqual(stats.mcnemar_exact(1, 6), 0.125)
        self.assertAlmostEqual(stats.mcnemar_exact(6, 1), 0.125)
        # n = 2, b = c = 1: the tail is 3/4, doubled and capped at 1
        self.assertEqual(stats.mcnemar_exact(1, 1), 1.0)

    def test_against_scipy_where_installed(self):
        try:
            from scipy.stats import binomtest
        except ImportError:
            self.skipTest("scipy not installed")
        for b, c in ((3, 12), (20, 31), (0, 9), (40, 40), (17, 5)):
            want = binomtest(min(b, c), b + c, 0.5).pvalue
            self.assertAlmostEqual(stats.mcnemar_exact(b, c), want, places=12, msg=(b, c))


class IntervalTest(unittest.TestCase):
    def test_wilson_zero_successes(self):
        # k = 0: the upper bound is z^2 / (n + z^2)
        z = stats.Z95
        lo, hi = stats.wilson(0, 10)
        self.assertEqual(lo, 0.0)
        self.assertAlmostEqual(hi, z * z / (10 + z * z), places=12)

    def test_wilson_bounds_are_exact_at_none_and_all(self):
        # Exactly 0 at k = 0 and 1 at k = n. Z95's last bit differs between Python builds, and
        # computing the bound leaves about 1e-17 for some n under each, so try its neighbours too.
        for z in (math.nextafter(stats.Z95, 0), stats.Z95, math.nextafter(stats.Z95, 9)):
            for n in range(1, 301):
                self.assertEqual(stats.wilson(0, n, z)[0], 0.0, (n, z))
                self.assertEqual(stats.wilson(n, n, z)[1], 1.0, (n, z))

    def test_newcombe_contains_the_difference_and_negates_on_swap(self):
        lo, hi = stats.newcombe_paired(50, 14, 6, 30)
        self.assertLess(lo, (14 - 6) / 100)
        self.assertGreater(hi, (14 - 6) / 100)
        slo, shi = stats.newcombe_paired(50, 6, 14, 30)
        self.assertAlmostEqual(slo, -hi, places=12)
        self.assertAlmostEqual(shi, -lo, places=12)

    def test_newcombe_by_hand(self):
        # a=50 b=14 c=6 d=30, n=100. p1 = .64, p2 = .56. ad - bc = 1500 - 84 = 1416 > 0, so the
        # corrected numerator is 1416 - 50 = 1366, over sqrt(64*36*56*44).
        z = stats.Z95
        l1, u1 = stats.wilson(64, 100)
        l2, u2 = stats.wilson(56, 100)
        phi = 1366 / math.sqrt(64 * 36 * 56 * 44)
        lo = 0.08 - math.sqrt((0.64 - l1) ** 2 - 2 * phi * (0.64 - l1) * (u2 - 0.56) + (u2 - 0.56) ** 2)
        hi = 0.08 + math.sqrt((u1 - 0.64) ** 2 - 2 * phi * (u1 - 0.64) * (0.56 - l2) + (0.56 - l2) ** 2)
        got = stats.newcombe_paired(50, 14, 6, 30, z)
        self.assertAlmostEqual(got[0], lo, places=12)
        self.assertAlmostEqual(got[1], hi, places=12)

    def test_correlation_narrows_the_interval(self):
        # Strongly concordant pairs give a narrower paired interval than phi = 0 would.
        lo, hi = stats.newcombe_paired(80, 5, 3, 12)
        l1, u1 = stats.wilson(85, 100)
        l2, u2 = stats.wilson(83, 100)
        unpaired_width = math.sqrt((0.85 - l1) ** 2 + (u2 - 0.83) ** 2) + \
            math.sqrt((u1 - 0.85) ** 2 + (0.83 - l2) ** 2)
        self.assertLess(hi - lo, unpaired_width)


class PowerTest(unittest.TestCase):
    def test_connor_by_hand(self):
        # psi = .2, delta = .1: (1.95996 * sqrt(.2) + 0.84162 * sqrt(.19))^2 / .01 = 154.6
        self.assertAlmostEqual(stats.mcnemar_required_n(0.1, 0.2), 154.6, delta=0.1)

    def test_min_detectable_inverts_the_sample_size(self):
        mde = stats.min_detectable(257, 0.15)
        self.assertIsNotNone(mde)
        self.assertAlmostEqual(stats.mcnemar_required_n(mde, 0.15), 257, delta=1e-6)

    def test_no_discordance_detects_nothing(self):
        self.assertIsNone(stats.min_detectable(257, 0.0))
        self.assertIsNone(stats.min_detectable(3, 0.01))


class PairedTest(unittest.TestCase):
    def _arms(self, a, b, c, d):
        first, second, k = {}, {}, 0
        for x, y, count in ((True, True, a), (True, False, b), (False, True, c), (False, False, d)):
            for _ in range(count):
                first[f"i{k}"], second[f"i{k}"] = x, y
                k += 1
        return first, second

    def test_counts_and_discordant_cells(self):
        f, s = self._arms(50, 14, 6, 30)
        p = stats.paired("A", f, "C", s)
        self.assertEqual((p.a, p.b, p.c, p.d, p.n), (50, 14, 6, 30, 100))
        self.assertAlmostEqual(p.difference, 0.08)
        self.assertAlmostEqual(p.p_value, stats.mcnemar_exact(14, 6))

    def test_small_difference_is_not_resolvable(self):
        f, s = self._arms(100, 11, 9, 137)
        p = stats.paired("A", f, "C", s)
        self.assertLess(abs(p.difference), p.min_detectable)
        self.assertEqual(p.verdict, stats.NOT_RESOLVABLE)

    def test_large_difference_is_reported(self):
        f, s = self._arms(100, 60, 5, 92)
        p = stats.paired("A", f, "C", s)
        self.assertEqual(p.verdict, "different at alpha")

    def test_unpaired_item_sets_are_refused(self):
        f, s = self._arms(5, 1, 1, 5)
        del s["i0"]
        s["other"] = True
        with self.assertRaises(stats.PairingError):
            stats.paired("A", f, "C", s)

    def test_benjamini_hochberg_by_hand(self):
        # sorted .005 .01 .03 .04 -> x4/1 .02, x4/2 .02, x4/3 .04, x4/4 .04, then made monotone
        got = stats.benjamini_hochberg([0.01, 0.04, 0.03, 0.005])
        for g, w in zip(got, [0.02, 0.04, 0.04, 0.02]):
            self.assertAlmostEqual(g, w)


if __name__ == "__main__":
    unittest.main()
