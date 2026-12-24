# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for the CB1 annotation-error pre-emption (story CB1.4, spec 7.5 and 9.4 F3).

Run: python3 -m unittest benchmarks.cb1.test_audit   (the quality gate runs it)

Synthetic items only: 300 ids in three concept strata. No benchmark data, no model.
"""

from __future__ import annotations

import pathlib
import unittest

from benchmarks.cb1 import audit, items as it

LICENCE = it.Licence("cb1-synthetic-fixture", "Apache-2.0", "written for this harness")
BEFORE, AFTER = "2026-12-23T09:00:00+00:00", "2026-12-23T10:00:00+00:00"


def snapshot(sizes=(("Summary Statistics", 150), ("Correlation Analysis", 90),
                    ("Outlier Detection", 60))) -> it.Snapshot:
    items, k = [], 0
    for concept, n in sizes:
        for _ in range(n):
            items.append(it.Item(str(k), f"q{k}", "", "@x[v]", "t.csv", (("x", "1"),), (concept,)))
            k += 1
    return it.Snapshot(items, pathlib.Path("."), LICENCE, {"questions.jsonl": str(sizes)})


def verdicts_for(sample, wrong=()):
    return [audit.Verdict(i, "label_wrong" if i in wrong else "label_correct", "auditor-1",
                          "gold disagrees with the table" if i in wrong else "")
            for i in sample.item_ids]


class DrawTest(unittest.TestCase):
    def test_proportional_strata_of_about_one_hundred(self):
        s = audit.draw(snapshot(), seed=11, now=BEFORE)
        self.assertEqual(len(s.item_ids), 100)
        self.assertEqual(s.allocation, (("Correlation Analysis", 90, 30),
                                        ("Outlier Detection", 60, 20),
                                        ("Summary Statistics", 150, 50)))
        ids = {int(i) for i in s.item_ids}
        self.assertEqual(sum(1 for i in ids if i < 150), 50)
        self.assertEqual(sum(1 for i in ids if 150 <= i < 240), 30)
        self.assertEqual(s.stratifier, "first_concept")

    def test_the_seed_reproduces_the_sample_and_another_seed_does_not(self):
        snap = snapshot()
        a = audit.draw(snap, seed=11, now=BEFORE)
        self.assertEqual(audit.draw(snap, seed=11, now=BEFORE), a)
        self.assertEqual(audit.draw(snap, seed=11, now=BEFORE).digest, a.digest)
        self.assertNotEqual(audit.draw(snap, seed=12, now=BEFORE).item_ids, a.item_ids)

    def test_largest_remainder_allocation(self):
        s = audit.draw(snapshot((("a", 7), ("b", 7), ("c", 7))), seed=1, size=10, now=BEFORE)
        self.assertEqual([x[2] for x in s.allocation], [4, 3, 3])
        small = audit.draw(snapshot((("a", 5), ("b", 3))), seed=1, now=BEFORE)
        self.assertEqual(len(small.item_ids), 8)


class F3Test(unittest.TestCase):
    def setUp(self):
        self.sample = audit.draw(snapshot(), seed=11, now=BEFORE)
        self.correct = {arm: {i.item_id: True for i in snapshot().items} for arm in "ABC"}

    def test_a_sample_drawn_after_scoring_is_refused(self):
        late = audit.draw(snapshot(), seed=11, now=AFTER)
        with self.assertRaisesRegex(audit.AuditError, "F3"):
            audit.report(self.correct, late, late.digest, verdicts_for(late), BEFORE)

    def test_a_sample_changed_after_it_was_recorded_is_refused(self):
        recorded = self.sample.digest
        swapped = audit.Sample(self.sample.seed, self.sample.stratifier, self.sample.allocation,
                               self.sample.item_ids[:-1] + ("299",), self.sample.items_snapshot,
                               self.sample.drawn_at)
        with self.assertRaisesRegex(audit.AuditError, "recorded"):
            audit.report(self.correct, swapped, recorded, verdicts_for(swapped), AFTER)

    def test_every_sampled_item_needs_its_own_verdict(self):
        v = verdicts_for(self.sample)
        with self.assertRaisesRegex(audit.AuditError, "no verdict"):
            audit.report(self.correct, self.sample, self.sample.digest, v[:-1], AFTER)
        with self.assertRaisesRegex(audit.AuditError, "two verdicts"):
            audit.report(self.correct, self.sample, self.sample.digest, v + v[:1], AFTER)
        outsider = audit.Verdict("not-sampled", "label_correct", "auditor-1")
        with self.assertRaisesRegex(audit.AuditError, "not in the sample"):
            audit.report(self.correct, self.sample, self.sample.digest, v + [outsider], AFTER)

    def test_a_verdict_is_closed_vocabulary_and_explained(self):
        with self.assertRaises(audit.AuditError):
            audit.Verdict("1", "probably fine", "auditor-1")
        with self.assertRaises(audit.AuditError):
            audit.Verdict("1", "label_wrong", "auditor-1")
        with self.assertRaises(audit.AuditError):
            audit.Verdict("1", "label_correct", " ")


class ReportTest(unittest.TestCase):
    def test_raw_and_audited_are_reported_separately_with_their_n(self):
        snap = snapshot()
        sample = audit.draw(snap, seed=11, now=BEFORE)
        wrong = set(sample.item_ids[:10])
        # On the ten mislabelled items arm A happens to match the bad label and arm C does not;
        # everywhere else both arms are right.
        correct = {"A": {i.item_id: True for i in snap.items},
                   "B": {i.item_id: False for i in snap.items},
                   "C": {i.item_id: i.item_id not in wrong for i in snap.items}}
        r = audit.report(correct, sample, sample.digest, verdicts_for(sample, wrong), AFTER)
        raw, aud = r["raw"], r["audited"]
        self.assertEqual((raw["n"], aud["n"]), (300, 90))
        self.assertEqual((raw["comparisons"][0]["b"], raw["comparisons"][0]["n"]), (10, 300))
        self.assertEqual((aud["comparisons"][0]["b"], aud["comparisons"][0]["n"]), (0, 90))
        self.assertEqual(r["audit"]["verdict_counts"]["label_wrong"], 10)
        self.assertEqual(len(r["audit"]["items"]), 100)
        first = r["audit"]["items"][0]
        self.assertEqual((first["item_id"], first["verdict"]), (sample.item_ids[0], "label_wrong"))
        self.assertIn("2601.08778 v3", r["source"])
        self.assertIn("PVLDB Vol 19 No 5", r["source"])
        self.assertNotIn("accuracy", str(r["raw"]))

    def test_an_absolute_figure_carries_its_n_and_the_cancellation_argument(self):
        text = audit.absolute("Arm A, reformat-on", 180, 257)
        self.assertIn("180/257", text)
        self.assertIn("largely cancel in the paired difference", text)
        self.assertIn("not comparable with any leaderboard", text)


if __name__ == "__main__":
    unittest.main()
