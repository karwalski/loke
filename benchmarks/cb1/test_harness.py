# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for the CB1 scoring harness (story CB1.2).

Run: python3 -m unittest benchmarks.cb1.test_harness   (the quality gate runs it)

Everything runs on the synthetic items in `fixtures/` with a scripted fake model and a fake
executor: no model, no provider, no network. The gold programs run in the harness sandbox.
"""

from __future__ import annotations

import pathlib
import shutil
import tempfile
import unittest
from unittest import mock

from benchmarks.cb1 import gold, harness as hn, items as it, scoring

FIX = pathlib.Path(__file__).resolve().parent / "fixtures"
LICENCE = it.Licence("cb1-synthetic-fixture", "Apache-2.0", "written for this harness")

PROMPTS = hn.Prompts(
    a="Q: {question}\nC: {constraints}\nF: {format}\nDATA:\n{data}\nAnswer.",
    b="Q: {question}\nC: {constraints}\nF: {format}\nPROFILE:\n{profile}\nAnswer.",
    c="Q: {question}\nC: {constraints}\nF: {format}\nPROFILE:\n{profile}\nReturn an artifact.",
    reask="Rejected: {reason}\nPrevious: {artifact}\nReturn an artifact.",
)
MODEL = hn.ModelConfig("fake-model", "fake-1", (("temperature", 0),), seed=7)


def config(**kw) -> hn.Config:
    return hn.Config(model=kw.get("model", MODEL), prompts=PROMPTS,
                     retry_budget=kw.get("retry_budget", 1), runs=kw.get("runs", 2))


def column_profile(item: it.Item, table: str) -> str:
    header, rows = it.table_rows(table)
    return f"columns={','.join(header)} rows={len(rows)}"


def leaking_profile(item: it.Item, table: str) -> str:
    return table


class FakeModel:
    """Answers by arm marker: arm A right, arm B wrong, arm C an artifact naming the item."""

    def __init__(self, snapshot: it.Snapshot, overflow: bool = False, errors: int = 0):
        self.by_question = {i.question: i for i in snapshot.items}
        self.prompts: list[str] = []
        self.overflow = overflow
        self.errors = errors

    def __call__(self, prompt: str) -> hn.ModelReply:
        self.prompts.append(prompt)
        if self.errors:
            self.errors -= 1
            raise hn.ModelError("503")
        if prompt.startswith("Rejected:"):
            return hn.ModelReply("ARTIFACT retry", 10, 5, "provider_reported")
        item = next(i for q, i in self.by_question.items() if f"Q: {q}\n" in prompt)
        if "DATA:" in prompt:
            if self.overflow:
                raise hn.ContextOverflow("too long")
            return hn.ModelReply("The answer is " + scoring.template_of(item.answers), 100, 20)
        if prompt.endswith("Return an artifact."):
            return hn.ModelReply(f"ARTIFACT {item.item_id}", 40, 15)
        return hn.ModelReply("I cannot know without the data.", 40, 10)


def executor_from(script):
    """An executor whose behaviour per item is a list of statuses, consumed in order."""
    state = {k: list(v) for k, v in script.items()}

    def run(artifact: str, item: it.Item) -> hn.ExecResult:
        queue = state.get(item.item_id, ["ok"])
        status = queue.pop(0) if len(queue) > 1 else queue[0]
        if status == "ok":
            return hn.ExecResult("ok", item.answers)
        return hn.ExecResult(status, (), f"{status} for {item.item_id}")
    return run


def load(tables: pathlib.Path | None = None) -> it.Snapshot:
    return it.load(FIX / "questions.jsonl", FIX / "labels.jsonl", tables or FIX / "tables", LICENCE)


class ItemsTest(unittest.TestCase):
    def test_loads_and_pins_every_file(self):
        snap = load()
        self.assertEqual([i.item_id for i in snap.items], ["1", "2", "3", "4"])
        self.assertEqual(snap.items[1].answers, (("mean_price", "3.00"), ("top_region", "south")))
        self.assertEqual(set(snap.file_hashes), {"questions.jsonl", "labels.jsonl",
                                                 "tables/sales.csv", "tables/visits.csv"})
        self.assertEqual(snap.digest, load().digest)
        self.assertEqual(snap.record()["licence"], "Apache-2.0")
        self.assertEqual(it.verify(snap), [])

    def test_a_changed_table_changes_the_digest_and_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            tables = pathlib.Path(tmp) / "tables"
            shutil.copytree(FIX / "tables", tables)
            snap = load(tables)
            with (tables / "visits.csv").open("a") as fh:
                fh.write("sat,1,1\n")
            self.assertEqual(it.verify(snap), ["tables/visits.csv"])
            self.assertNotEqual(load(tables).digest, snap.digest)

    def test_a_question_without_a_label_is_refused_not_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            labels = pathlib.Path(tmp) / "labels.jsonl"
            labels.write_text("\n".join((FIX / "labels.jsonl").read_text().splitlines()[:3]))
            with self.assertRaisesRegex(it.ItemError, "question 4 has no label"):
                it.load(FIX / "questions.jsonl", labels, FIX / "tables", LICENCE)

    def test_a_licence_record_is_required(self):
        with self.assertRaises(it.ItemError):
            it.Licence("dabench", " ", "arXiv:2401.05507")


class ScoringTest(unittest.TestCase):
    def test_every_sub_question_must_be_right(self):
        item = load().items[1]
        self.assertTrue(scoring.score("@mean_price[3.0] and @top_region[south]", item).correct)
        half = scoring.score("@mean_price[3.0] @top_region[north]", item)
        self.assertFalse(half.correct)
        self.assertTrue(half.readable)
        self.assertEqual(half.subs, (("mean_price", True), ("top_region", False)))

    def test_prose_without_the_template_is_unreadable(self):
        s = scoring.score("The mean price is 3.00 and south sold most.", load().items[1])
        self.assertFalse(s.correct)
        self.assertFalse(s.readable)

    def test_numbers_compare_within_tolerance_and_last_value_counts(self):
        item = load().items[0]
        self.assertTrue(scoring.score("@total_units[55.0000000001]", item).correct)
        self.assertFalse(scoring.score("@total_units[55.1]", item).correct)
        self.assertTrue(scoring.score("@total_units[54] then @total_units[55]", item).correct)


class GoldTest(unittest.TestCase):
    def test_fixture_items_are_gold_executable(self):
        report = gold.check(load(), FIX / "gold")
        self.assertEqual(report.executable_ids, ["1", "2", "3", "4"])
        self.assertEqual([o.basis for o in report.outcomes], ["program", "label-only", "label-only", "program"])
        self.assertFalse(report.void)

    def test_a_gold_program_that_disagrees_excludes_the_item_and_voids_past_ten_percent(self):
        with tempfile.TemporaryDirectory() as tmp:
            programs = pathlib.Path(tmp)
            shutil.copy(FIX / "gold" / "1.py", programs / "1.py")
            (programs / "4.py").write_text('print("@r[0.10]")\n')
            report = gold.check(load(), programs)
        self.assertEqual(report.excluded[0].item_id, "4")
        self.assertIn("does not match the label", report.excluded[0].reason)
        self.assertEqual(report.record()["excluded"], [{"item_id": "4",
                         "reason": "gold program output does not match the label"}])
        self.assertTrue(report.void)  # 1 of 4 is 25%, over X4's 10%

    def test_the_sandbox_has_an_empty_environment_and_a_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            prog = pathlib.Path(tmp) / "p.py"
            prog.write_text("import os, sys\nprint(' '.join(sorted(os.environ)))\nprint(sys.flags.isolated)\n")
            with mock.patch.dict("os.environ", {"CB1_PARENT_SECRET": "x"}):
                code, out = gold.run_sandboxed(prog, FIX / "tables" / "sales.csv")
            self.assertEqual(code, 0)
            names, isolated = out.split("\n")[:2]
            # macOS's runtime adds LC_CTYPE and __CF_USER_TEXT_ENCODING itself; nothing is inherited
            self.assertLessEqual(set(names.split()), {"HOME", "PATH", "LC_CTYPE", "__CF_USER_TEXT_ENCODING"})
            self.assertIn("HOME", names.split())
            self.assertEqual(isolated, "1")
            prog.write_text("while True:\n    pass\n")
            with mock.patch.object(gold, "WALL_SECONDS", 1):
                self.assertEqual(gold.run_sandboxed(prog, FIX / "tables" / "sales.csv")[0], -1)


class HarnessTest(unittest.TestCase):
    def setUp(self):
        self.snap = load()
        self.gold = gold.check(self.snap)

    def build(self, model=None, profile=column_profile, executor=None, **kw):
        cfg = config(**kw)
        model = model or FakeModel(self.snap)
        h = hn.Harness(self.snap, cfg, model, profile, executor or executor_from({}))
        return h, cfg.digest(self.snap), model

    def test_every_arm_gets_every_item_in_every_run(self):
        h, digest, _ = self.build()
        out = h.run(digest, self.gold)
        self.assertEqual(sorted(out), [(r, a) for r in range(2) for a in "ABC"])
        for outputs in out.values():
            self.assertEqual([o.item_id for o in outputs], ["1", "2", "3", "4"])
        a = {o.item_id: scoring.score(o.text, it_) .correct
             for o, it_ in zip(out[(0, "A")], self.snap.items)}
        self.assertEqual(set(a.values()), {True})
        self.assertEqual([o.status for o in out[(0, "C")]], ["executed"] * 4)

    def test_arm_a_carries_the_whole_table_and_b_and_c_carry_no_row(self):
        h, digest, model = self.build()
        h.run(digest, self.gold)
        sales = (FIX / "tables" / "sales.csv").read_text()
        a_prompts = [p for p in model.prompts if "DATA:" in p]
        self.assertTrue(any(sales in p for p in a_prompts))
        for p in model.prompts:
            if "PROFILE:" in p:
                self.assertNotIn("Wexford-7731", p)

    def test_a_profile_that_leaks_a_row_voids_the_run(self):
        h, digest, model = self.build(profile=leaking_profile)
        with self.assertRaises(hn.VoidRun) as ctx:
            h.run(digest, self.gold)
        self.assertEqual(ctx.exception.code, "Z1")
        self.assertFalse(any("PROFILE:" in p for p in model.prompts), "the leaking prompt was sent")

    def test_the_reask_is_checked_for_the_sentinel_too(self):
        prompts = hn.Prompts(PROMPTS.a, PROMPTS.b, PROMPTS.c, "Rejected: {reason} {artifact}")
        snap = self.snap

        def leaking_executor(artifact, item):
            return hn.ExecResult("rejected", (), "row Wexford-7731 not allowed")
        cfg = hn.Config(MODEL, prompts, 1, 1)
        h = hn.Harness(snap, cfg, FakeModel(snap), column_profile, leaking_executor)
        with self.assertRaises(hn.VoidRun) as ctx:
            h.run(cfg.digest(snap), self.gold)
        self.assertEqual(ctx.exception.code, "Z1")

    def test_a_configuration_other_than_the_preregistered_one_is_void(self):
        h, digest, _ = self.build()
        other = config(model=hn.ModelConfig("fake-model", "fake-2", (("temperature", 0),), 7))
        with self.assertRaises(hn.VoidRun) as ctx:
            h.run(other.digest(self.snap), self.gold)
        self.assertEqual(ctx.exception.code, "Z6")

    def test_gold_void_stops_the_run_before_any_dispatch(self):
        h, digest, model = self.build()
        bad = gold.GoldReport([gold.GoldOutcome(i.item_id, i.item_id != "2", "label-only")
                               for i in self.snap.items])
        with self.assertRaises(hn.VoidRun) as ctx:
            h.run(digest, bad)
        self.assertEqual(ctx.exception.code, "Z5")
        self.assertEqual(model.prompts, [])

    def test_context_failure_is_an_arm_a_loss_not_a_skip(self):
        h, digest, _ = self.build(model=FakeModel(self.snap, overflow=True))
        out = h.run(digest, self.gold)
        self.assertEqual([o.status for o in out[(0, "A")]], ["context_failure"] * 4)
        self.assertEqual(len(out[(0, "A")]), 4)

    def test_rejections_consume_the_retry_budget_then_score_incorrect(self):
        ex = executor_from({"1": ["rejected", "ok"], "2": ["rejected"], "3": ["inexpressible"]})
        h, digest, _ = self.build(executor=ex, runs=1)
        c = {o.item_id: o for o in h.run(digest, self.gold)[(0, "C")]}
        self.assertEqual((c["1"].status, c["1"].reasks), ("executed", 1))
        self.assertEqual((c["2"].status, c["2"].reasks, len(c["2"].dispatches)), ("rejected", 1, 2))
        self.assertEqual(c["3"].status, "inexpressible")
        cov = hn.coverage(self.snap, list(c.values()))
        self.assertEqual((cov["expressible"], cov["items"]), (3, 4))
        self.assertEqual(cov["inexpressible"], [{"item_id": "3", "reason": "inexpressible for 3"}])
        self.assertEqual(cov["by_domain"]["tourism"], {"expressible": 1, "n": 2, "descriptive_only": True})

    def test_model_errors_consume_the_same_budget_in_every_arm(self):
        h, digest, _ = self.build(model=FakeModel(self.snap, errors=1), runs=1)
        out = h.run(digest, self.gold)
        first = out[(0, "A")][0]
        self.assertEqual(first.status, "answered")
        self.assertEqual([d.kind for d in first.dispatches], ["retry"])
        h, digest, _ = self.build(model=FakeModel(self.snap, errors=2), runs=1)
        self.assertEqual(h.run(digest, self.gold)[(0, "A")][0].status, "model_error")

    def test_compare_reports_the_primary_and_corrected_secondaries(self):
        correct = {"A": {"1": True, "2": True, "3": True, "4": False},
                   "B": {"1": False, "2": False, "3": False, "4": False},
                   "C": {"1": True, "2": False, "3": True, "4": True}}
        rows = hn.compare(correct)
        self.assertEqual([r["comparison"] for r in rows], ["A vs C", "A vs B", "B vs C"])
        self.assertEqual((rows[0]["b"], rows[0]["c"], rows[0]["role"]), (1, 1, "primary"))
        self.assertIn("bh_adjusted_p", rows[1])
        self.assertNotIn("bh_adjusted_p", rows[0])
        sub = hn.compare(correct, subset=["1", "2"])
        self.assertEqual(sub[0]["n"], 2)


if __name__ == "__main__":
    unittest.main()
