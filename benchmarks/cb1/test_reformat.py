# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for the CB1 output contract, stages 1 and 2 (story CB1.2a, spec 6.4 and 6.5).

Run: python3 -m unittest benchmarks.cb1.test_reformat   (the quality gate runs it)

The arms run through the CB1.2 harness on the synthetic fixtures with the fake generation
model; stage 2 is a fake reformat model that records every prompt it is given. No model runs.
"""

from __future__ import annotations

import json
import pathlib
import re
import tempfile
import unittest
from fractions import Fraction

from benchmarks.cb1 import gold, harness as hn, reformat as rf
from benchmarks.cb1.test_harness import (MODEL, PROMPTS, FakeModel, column_profile,
                                         executor_from, load)
from benchmarks.lib import result

STAGE2_PROMPT = ("Rewrite the response into the required format.\nQuestion: {question}\n"
                 "Format: {format}\nResponse: {response}\n")
PAIR = re.compile(r"(\w+) = ([^;.\n]+(?:\.\d+)?)")


class FakeReformat:
    """Turns `name = value` pairs and existing `@name[value]` into the template; prose to nothing."""

    def __init__(self):
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        response = prompt.split("Response: ", 1)[1]
        found = re.findall(r"@\w+\[.*?\]", response)
        found += [f"@{k}[{v.strip()}]" for k, v in PAIR.findall(response)]
        return " ".join(found) + "  \n"   # trailing whitespace, to check it is kept verbatim


def reformatter(model=None, prompt=STAGE2_PROMPT, decoding=(("temperature", 0),)) -> rf.Reformatter:
    return rf.Reformatter(model or FakeReformat(), "fake-reformat", "fr-1", prompt, decoding)


class Run:
    """The three arms on the fixtures, for `runs` run indices."""

    def __init__(self, runs=3, executor=None, model=None):
        self.snap = load()
        self.stage2 = reformatter()
        self.config = hn.Config(MODEL, PROMPTS, 1, runs, stage2_digest=self.stage2.digest)
        h = hn.Harness(self.snap, self.config, model or FakeModel(self.snap), column_profile,
                       executor or executor_from({}))
        self.outputs = h.run(self.config.digest(self.snap), gold.check(self.snap))

    def score(self):
        return rf.score(self.snap, self.outputs, self.stage2, self.stage2.digest, self.config)


class Stage1Test(unittest.TestCase):
    def test_a_and_b_are_the_identity_and_c_is_the_fixed_template(self):
        run = Run(runs=1)
        a, b, c = (run.outputs[(0, arm)][0] for arm in "ABC")
        self.assertEqual(rf.stage1(a), a.text)
        self.assertEqual(rf.stage1(b), b.text)
        self.assertEqual(rf.stage1(c), "The computed result is: total_units = 55.")
        self.assertNotIn("@", rf.stage1(c), "arm C's parseability must end at stage 1")

    def test_a_loss_renders_empty_and_scores_incorrect_both_ways(self):
        run = Run(runs=1, executor=executor_from({"1": ["inexpressible"]}))
        scored = run.score()
        c1 = scored[(0, "C")][0]
        self.assertEqual((c1.intermediate, c1.correct_off, c1.correct_on), ("", False, False))


    def test_a_loss_stays_incorrect_whatever_stage_2_invents(self):
        run = Run(runs=1, model=FakeModel(load(), overflow=True))
        inventive = reformatter(model=lambda prompt: "@total_units[55]")
        run.config = hn.Config(MODEL, PROMPTS, 1, 1, stage2_digest=inventive.digest)
        scored = rf.score(run.snap, run.outputs, inventive, inventive.digest, run.config)
        a1 = scored[(0, "A")][0]
        self.assertEqual((a1.reformatted, a1.correct_on), ("@total_units[55]", False))


class Stage2Test(unittest.TestCase):
    def test_every_output_of_every_arm_goes_through_stage_2(self):
        run = Run(runs=2)
        scored = run.score()
        self.assertEqual(len(run.stage2.calls), 2 * 3 * 4)
        # arm A's text is already in template form, and is still reformatted (no bypass, O4)
        a = scored[(0, "A")][0]
        self.assertTrue(a.compliant)
        self.assertIn("@total_units[55]", run.stage2.calls[0].prompt)

    def test_stage_2_never_sees_the_arm(self):
        run = Run(runs=1)
        run.score()
        for call in run.stage2.calls:
            self.assertNotIn("ARTIFACT", call.prompt)
            self.assertNotRegex(call.prompt, r"\barm\b|PROFILE|DATA:")
        item = run.snap.items[0]
        s2 = reformatter()
        same = "The total is 55."
        s2.apply(same, item)
        s2.apply(same, item)
        self.assertEqual(s2.calls[0].prompt, s2.calls[1].prompt)

    def test_a_template_naming_the_arm_or_data_is_refused(self):
        for bad in ("{arm}: {response}", "{response} {data}", "{response} {artifact}", "{question}"):
            with self.assertRaises(ValueError, msg=bad):
                reformatter(prompt=bad)

    def test_outputs_are_recorded_verbatim(self):
        run = Run(runs=1)
        scored = run.score()
        self.assertTrue(run.stage2.calls[0].output.endswith("  \n"))
        self.assertEqual(scored[(0, "A")][0].reformatted, run.stage2.calls[0].output)

    def test_the_digest_covers_prompt_decoding_and_model(self):
        base = reformatter().digest
        self.assertNotEqual(reformatter(prompt=STAGE2_PROMPT + " ").digest, base)
        self.assertNotEqual(reformatter(decoding=(("temperature", 0.1),)).digest, base)
        other = rf.Reformatter(FakeReformat(), "fake-reformat", "fr-2", STAGE2_PROMPT,
                               (("temperature", 0),))
        self.assertNotEqual(other.digest, base)

    def test_a_changed_stage_2_voids_the_run(self):
        run = Run(runs=1)
        changed = reformatter(prompt=STAGE2_PROMPT + "Be generous.\n")
        with self.assertRaises(hn.VoidRun) as ctx:
            rf.score(run.snap, run.outputs, changed, run.stage2.digest, run.config)
        self.assertEqual(ctx.exception.code, "Z2")
        with self.assertRaises(hn.VoidRun):
            rf.score(run.snap, run.outputs, changed, changed.digest, run.config)


class TableTest(unittest.TestCase):
    def test_both_conditions_delta_and_compliance_per_arm(self):
        t = rf.table(Run(runs=3).score())
        a, b, c = (t["arms"][x] for x in "ABC")
        self.assertEqual(a["runs"], 2, "the warm-up run is discarded")
        self.assertEqual((a["accuracy_off"], a["accuracy_on"], a["format_compliance"]), (1, 1, 1))
        self.assertEqual((b["accuracy_off"], b["accuracy_on"]), (0, 0))
        self.assertEqual((c["accuracy_off"], c["accuracy_on"], c["format_compliance"]), (0, 1, 0))
        self.assertEqual(c["reformat_delta"], 1)
        # A gains 0 from stage 2 and C gains 1: far past 5 pp, so the primary goes reformat-off
        self.assertTrue(t["symmetry_gate_exceeded"])
        self.assertEqual(t["primary_condition"], "reformat-off")
        self.assertIn("reformat-off (O9)", t["finding"])

    def _scored(self, gains):
        """20 items per arm, all correct off; `gains[arm]` items correct only after stage 2."""
        out = {}
        for arm in hn.ARMS:
            out[(0, arm)] = [rf.Scored(str(i), arm, 0, "", "", i < 10, i < 10 + gains[arm], True)
                             for i in range(20)]
        return out

    def test_the_gate_is_more_than_five_points_not_five(self):
        # deltas 1/20 = 5 pp against 0: exactly at the margin, not over it
        at = rf.table(self._scored({"A": 0, "B": 0, "C": 1}))
        self.assertEqual(at["delta_spread"], Fraction(1, 20))
        self.assertFalse(at["symmetry_gate_exceeded"])
        self.assertEqual(at["primary_condition"], "reformat-on")
        over = rf.table(self._scored({"A": 0, "B": 0, "C": 2}))
        self.assertTrue(over["symmetry_gate_exceeded"])

    def test_the_gold_executable_subset_is_reported_separately(self):
        t = rf.table(self._scored({"A": 0, "B": 0, "C": 2}), subset=[str(i) for i in range(10)])
        self.assertEqual(t["arms"]["C"]["n_items"], 10)
        self.assertEqual(t["arms"]["C"]["reformat_delta"], 0)

    def test_paired_comparisons_take_one_run_and_condition(self):
        run = Run(runs=2)
        scored = run.score()
        rows = hn.compare(rf.correct_by_arm(scored, 1, "reformat-on"))
        self.assertEqual((rows[0]["comparison"], rows[0]["b"], rows[0]["c"]), ("A vs C", 0, 0))
        rows = hn.compare(rf.correct_by_arm(scored, 1, "reformat-off"))
        self.assertEqual((rows[0]["b"], rows[0]["c"]), (4, 0))

    def test_measurements_pass_the_result_sink(self):
        run = Run(runs=3)
        rows = rf.measurements(run.score(), run.snap, run.config, "cb1-synthetic-fixture")
        self.assertEqual(len(rows), 9)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "r.jsonl"
            for m in rows:
                result.write(m, path=path)
            written = [json.loads(line) for line in path.read_text().splitlines()]
        c_on = next(r for r in written if r["arm"] == "C" and r["metric"] == "accuracy_reformat_on")
        self.assertEqual((c_on["value"], c_on["runs"], c_on["model_version"]), (1.0, 2, "fake-1"))
        self.assertIn(run.stage2.digest, c_on["notes"])
        self.assertIn("not novel", c_on["caveat"])


if __name__ == "__main__":
    unittest.main()
