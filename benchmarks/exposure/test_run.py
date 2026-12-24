# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for the EM1.2 dose-response harness (exposure-metric.md §7.1).

Run: python3 -m unittest benchmarks.exposure.test_run   (the quality gate runs it)
"""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from benchmarks.exposure import run as ex  # noqa: E402


def small():
    p = json.loads(json.dumps(ex.load_prereg()))
    p["targets"], p["population"]["dataset_size"], p["bootstrap"] = 150, 300, 200
    return p


class SelfTest(unittest.TestCase):
    def test_guards_pass(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ex.self_test(), 0)


class Design(unittest.TestCase):
    def test_d2_five_levels_including_zero_for_every_component(self):
        for comp, spec in ex.load_prereg()["components"].items():
            self.assertGreaterEqual(len(spec["doses"]), 5, comp)
            self.assertIn(0, spec["doses"], comp)

    def test_d4_only_the_disclosure_varies(self):
        # Same seed, two doses: the datasets the attack runs against are identical.
        import random
        p = small()
        dom = ex.domains(p)
        a = ex.make_records(random.Random(5), 50, dom, p)
        b = ex.make_records(random.Random(5), 50, dom, p)
        self.assertEqual(a, b)

    def test_surrogates_are_from_the_same_domain(self):
        import random
        p = small()
        dom = ex.domains(p)
        rng = random.Random(1)
        train = ex.make_records(rng, 300, dom, p)
        pl = ex.build_payload(rng, train, "real_values", 0, dom, p)
        for row in pl["rows"]:
            for c in ex.QI:
                self.assertIn(row[c], dom[c])


class DoseResponse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = small()
        cls.p = p
        cls.rows = [ex.run_config(p, "entities", d, 3) for d in (0, 2, 4)]

    def test_entities_dose_moves_singling_out_and_inference(self):
        for axis in ("S", "I"):
            seq = [r[axis]["risk"] for r in self.rows]
            self.assertEqual(seq, sorted(seq), f"{axis} not monotone in entity dose: {seq}")
            self.assertGreater(self.rows[-1][axis]["risk_lo"], self.rows[0][axis]["risk_hi"])

    def test_zero_dose_shows_no_risk(self):
        for axis in ("S", "L", "I"):
            self.assertLessEqual(self.rows[0][axis]["risk_lo"], 0.0, f"{axis} leaks at dose 0")


if __name__ == "__main__":
    unittest.main()
