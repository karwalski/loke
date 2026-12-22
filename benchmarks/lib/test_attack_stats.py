# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for benchmarks/lib/attack_stats.py: Anonymeter's estimator and the low-FPR operating point.

Run: python3 -m unittest benchmarks.lib.test_attack_stats   (the quality gate runs it)
"""

from __future__ import annotations

import math
import unittest

from benchmarks.lib import attack_stats as st


class Anonymeter(unittest.TestCase):
    def test_wilson_is_equation_1(self):
        # Hand-computed from Eq. (1) with z = 1.959964: 30 of 120.
        z = 1.959963984540054
        r, d = st.wilson(30, 120)
        self.assertAlmostEqual(r, (30 + z * z / 2) / (120 + z * z), places=12)
        self.assertAlmostEqual(d, z / (120 + z * z) * math.sqrt(30 * 90 / 120 + z * z / 4), places=12)

    def test_point_estimate_is_the_wilson_centre(self):
        self.assertGreater(st.wilson(0, 50)[0], 0.0)
        self.assertLess(st.wilson(50, 50)[0], 1.0)

    def test_risk_is_equation_3_on_the_papers_example(self):
        self.assertAlmostEqual(st.risk(0.9, 0.8), 0.5, places=12)
        self.assertAlmostEqual(st.risk(0.3, 0.3), 0.0, places=12)

    def test_undefined_inputs_raise(self):
        with self.assertRaises(ValueError):
            st.wilson(0, 0)
        with self.assertRaises(ValueError):
            st.risk(1.0, 1.0)


class LowFPR(unittest.TestCase):
    def test_operating_point_never_exceeds_the_target_fpr(self):
        neg = [i / 1000 for i in range(1000)]
        pos = [0.995, 0.9985, 0.9995, 2.0]
        t, n, _ = st.tpr_at_fpr(pos, neg, 0.01)
        # At most 10 of 1000 negatives may lie above the threshold (0.989): all 4 positives clear it.
        self.assertEqual((t, n), (1.0, 4))
        t, _, _ = st.tpr_at_fpr(pos, neg, 0.001)
        # One negative (0.999) may lie above; the threshold is 0.998, so 0.995 is not counted.
        self.assertEqual(t, 0.75)

    def test_ties_at_the_threshold_are_not_counted(self):
        t, _, _ = st.tpr_at_fpr([0.5] * 10, [0.5] * 1000, 0.01)
        self.assertEqual(t, 0.0)

    def test_unresolvable_fpr_says_so_with_counts(self):
        t, n, note = st.tpr_at_fpr([1.0] * 5, [0.0] * 500, 0.001)
        self.assertIsNone(t)
        self.assertEqual(n, 5)
        self.assertIn("500 negatives", note)


class Bootstrap(unittest.TestCase):
    def test_seeded_and_brackets_the_difference(self):
        tr = [True] * 60 + [False] * 40
        co = [True] * 20 + [False] * 80
        a = st.bootstrap(tr, co, st.advantage, iterations=500, seed=3)
        self.assertEqual(a, st.bootstrap(tr, co, st.advantage, iterations=500, seed=3))
        self.assertLess(a[0], 0.4)
        self.assertGreater(a[1], 0.4)
        self.assertGreater(a[0], 0.2)


if __name__ == "__main__":
    unittest.main()
