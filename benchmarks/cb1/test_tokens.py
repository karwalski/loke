# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for CB1 token and cost accounting (story CB1.5, spec section 8).

Run: python3 -m unittest benchmarks.cb1.test_tokens   (the quality gate runs it)

The arms run through the CB1.2 harness and CB1.2a scoring on the synthetic fixtures with fake
models that report fixed token counts. The prices below are made up for the arithmetic and are
not any provider's.
"""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

from benchmarks.cb1 import harness as hn, reformat as rf, tokens as tk
from benchmarks.cb1.test_harness import MODEL, executor_from
from benchmarks.cb1.test_reformat import Run
from benchmarks.lib import result

PRICE = tk.Price("fake-model", "fake-1", 3.0, 15.0, "USD", "2026-12-23", "made up for this test")


def per_arm(run: Run, index: int = 0, condition: str = "reformat-on") -> dict[str, tk.ArmTokens]:
    correct = rf.correct_by_arm(run.score(), index, condition)
    return {arm: tk.account(run.outputs[(index, arm)], correct[arm]) for arm in hn.ARMS}


def output(item_id, arm, *dispatches):
    return hn.ArmOutput(item_id, arm, 0, "answered", dispatches=list(dispatches))


def dispatch(tin, tout, kind="initial", source="heuristic", nbytes=100):
    return hn.Dispatch(kind, nbytes, tin, tout, source)


class PerCompletedTaskTest(unittest.TestCase):
    def test_tokens_per_completed_task_against_arm_a(self):
        t = tk.table(per_arm(Run(runs=1)), "fake-tokeniser")
        a, b, c = (t["arms"][x] for x in "ABC")
        # A: 4 items x (100 in + 20 out), all completed. C: 4 x (40 + 15), all completed.
        self.assertEqual((a["tokens"], a["completed"], a["tokens_per_completed_task"]), (480, 4, 120))
        self.assertEqual(c["tokens_per_completed_task"], 55)
        self.assertAlmostEqual(c["ratio_to_A"], 55 / 120)
        # B completed nothing: no figure, rather than a zero that reads as free
        self.assertEqual((b["completed"], b["tokens_per_completed_task"], b["ratio_to_A"]), (0, None, None))
        self.assertEqual(t["baseline"], "A")
        self.assertEqual(t["tokenizer"], "fake-tokeniser")

    def test_a_reduction_that_breaks_the_task_is_not_a_reduction(self):
        outs = [output(str(i), "C", dispatch(40, 10)) for i in range(4)]
        all_right = tk.account(outs, {str(i): True for i in range(4)})
        half_right = tk.account(outs, {str(i): i < 2 for i in range(4)})
        self.assertEqual(all_right.per_completed, 50)
        self.assertEqual(half_right.per_completed, 100)

    def test_scores_from_other_items_are_refused(self):
        outs = [output("1", "A", dispatch(1, 1))]
        with self.assertRaises(tk.AccountingError):
            tk.account(outs, {"2": True})


class EveryDispatchTest(unittest.TestCase):
    def test_reasks_count_against_arm_c(self):
        run = Run(runs=1, executor=executor_from({"1": ["rejected", "ok"]}))
        c = per_arm(run)["C"]
        # item 1: the first artifact (40 + 15) and the re-ask (10 + 5); items 2-4: 40 + 15 each
        self.assertEqual((c.dispatches, c.tokens), (5, 4 * 55 + 15))
        self.assertTrue(c.mixed_sources)
        self.assertEqual(c.tokens_source, "heuristic")

    def test_a_returned_result_counts_too(self):
        outs = [output("1", "C", dispatch(40, 10), dispatch(30, 5, kind="result_return", nbytes=60))]
        t = tk.account(outs, {"1": True})
        self.assertEqual((t.tokens, t.bytes_out, t.dispatches), (85, 160, 2))

    def test_a_dispatch_without_a_count_is_refused_not_zero(self):
        outs = [output("1", "A", dispatch(None, 10))]
        with self.assertRaisesRegex(tk.AccountingError, "not counted as zero"):
            tk.account(outs, {"1": True})

    def test_provider_reported_only_is_not_an_estimate(self):
        t = tk.account([output("1", "A", dispatch(5, 5, source="provider_reported"))], {"1": True})
        self.assertFalse(t.estimated)
        with self.assertRaises(tk.AccountingError):
            tk.account([output("1", "A", dispatch(5, 5, source="estimated"))], {"1": True})

    def test_the_tokeniser_must_be_named(self):
        with self.assertRaises(tk.AccountingError):
            tk.table(per_arm(Run(runs=1)), " ")


class CostTest(unittest.TestCase):
    def test_cost_line_names_model_version_and_price_date(self):
        a = per_arm(Run(runs=1))["A"]
        line = tk.cost_line(a, PRICE, MODEL)
        # (400 x 3 + 80 x 15) / 1e6 = 0.0024 USD over 4 completed tasks
        self.assertIn("0.000600 USD per completed task", line)
        for part in ("fake-model fake-1", "2026-12-23", "estimated tokens"):
            self.assertIn(part, line)

    def test_a_price_for_another_model_or_without_a_date_is_refused(self):
        a = per_arm(Run(runs=1))["A"]
        other = tk.Price("fake-model", "fake-0", 3.0, 15.0, "USD", "2026-12-23", "made up")
        with self.assertRaises(tk.AccountingError):
            tk.cost_line(a, other, MODEL)
        with self.assertRaises(tk.AccountingError):
            tk.Price("fake-model", "fake-1", 3.0, 15.0, "USD", "December", "made up")

    def test_no_completed_task_has_no_cost(self):
        b = per_arm(Run(runs=1))["B"]
        self.assertIn("no completed task", tk.cost_line(b, PRICE, MODEL))


class MeasurementsTest(unittest.TestCase):
    def test_rows_pass_the_result_sink_and_an_arm_with_no_completion_is_not_written(self):
        run = Run(runs=3)
        runs = [per_arm(run, i) for i in range(3)]
        rows = tk.measurements(runs, "fake-tokeniser", run.config, "cb1-synthetic-fixture", 4)
        self.assertEqual(sorted({(m.arm, m.metric) for m in rows}),
                         [("A", "tokens_per_completed_task"), ("A", "tokens_per_completed_task_ratio_to_A"),
                          ("C", "tokens_per_completed_task"), ("C", "tokens_per_completed_task_ratio_to_A")])
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "r.jsonl"
            for m in rows:
                result.write(m, path=path)
            written = [json.loads(x) for x in path.read_text().splitlines()]
        c = next(r for r in written if r["arm"] == "C" and r["metric"] == "tokens_per_completed_task")
        self.assertEqual((c["value"], c["runs"], c["tokenizer"]), (55.0, 2, "fake-tokeniser"))
        self.assertEqual(c["caveat"], "an estimate, not a measured count")


if __name__ == "__main__":
    unittest.main()
