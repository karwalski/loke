# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for the PL1.4 linkage harness, run against its test-fake attacker.

Run: python3 -m unittest benchmarks.linkage.test_run   (the quality gate runs it)

These test the INSTRUMENT: that the corpus meets the findings §6 sizing, that each arm scopes
its surrogates as named, that the re-paired control is really disjoint, that control
correction removes the structural inflation a raw rate would report, and that no figure from
a fake or unregistered attacker can be recorded. None of them is a linkage result.
"""

from __future__ import annotations

import contextlib
import io
import unittest
from collections import defaultdict

from benchmarks.linkage import run as lk  # noqa: E402

CORPUS = lk.make_corpus()


class Corpus(unittest.TestCase):
    def test_sizing_meets_findings_section_6(self):
        seen = defaultdict(list)
        for p in CORPUS.prompts:
            for e in p.entities:
                seen[e].append(p)
        self.assertGreaterEqual(len(CORPUS.entities), 200)
        self.assertTrue(all(len(v) >= 5 for v in seen.values()), "an entity is in fewer than 5 prompts")
        multi = sum(1 for v in seen.values() if len({p.session for p in v}) >= 2)
        self.assertEqual(multi, len(seen), "an entity never crosses a session, so it cannot be linked")

    def test_deterministic(self):
        a, b = lk.make_corpus(), lk.make_corpus()
        self.assertEqual([(p.session, p.entities, p.template) for p in a.prompts],
                         [(p.session, p.entities, p.template) for p in b.prompts])


class Arms(unittest.TestCase):
    def _surrogates(self, arm, style):
        out = defaultdict(list)
        for pid, pl in lk.render(CORPUS, arm, style, salt=lk.SEED).items():
            for eid, s in pl["surrogates"].items():
                out[eid].append((CORPUS.prompts[pid].session, pid, s))
        return out

    def test_substituted_arms_never_carry_the_real_name(self):
        for arm in ("A", "B", "C"):
            for style in lk.STYLES:
                for pid, pl in lk.render(CORPUS, arm, style, salt=lk.SEED).items():
                    for eid in CORPUS.prompts[pid].entities:
                        self.assertNotIn(CORPUS.entities[eid].name, pl["text"],
                                         f"arm {arm}/{style} forwarded the real name")

    def test_arm_d_is_the_real_value(self):
        for eid, uses in self._surrogates("D", "type_consistent").items():
            self.assertTrue(all(s == CORPUS.entities[eid].name for _, _, s in uses))

    def test_arm_a_is_one_surrogate_per_entity_everywhere(self):
        for style in lk.STYLES:
            for uses in self._surrogates("A", style).values():
                self.assertEqual(len({s for _, _, s in uses}), 1, f"A/{style} is not global")

    def test_arm_b_is_scoped_to_the_session(self):
        changed = 0
        for uses in self._surrogates("B", "type_consistent").values():
            by_sess = defaultdict(set)
            for sess, _, s in uses:
                by_sess[sess].add(s)
            self.assertTrue(all(len(v) == 1 for v in by_sess.values()), "B varies inside a session")
            changed += len({s for v in by_sess.values() for s in v}) > 1
        self.assertGreater(changed, len(CORPUS.entities) * 0.9, "B does not change across sessions")

    def test_arm_c_opaque_is_the_per_request_ordinal(self):
        for uses in self._surrogates("C", "opaque_token").values():
            self.assertTrue(all(s == "[PERSON_1]" for _, _, s in uses))


class Pairs(unittest.TestCase):
    def test_positives_share_an_entity_across_sessions_and_controls_never_do(self):
        pos, neg = lk.make_pairs(CORPUS, 1000)
        sess = {p.pid: p.session for p in CORPUS.prompts}
        self.assertEqual((len(pos), len(neg)), (1000, 1000))
        self.assertTrue(all(p.same and sess[p.a_pid] != sess[p.b_pid] for p in pos))
        self.assertTrue(all(not p.same and sess[p.a_pid] != sess[p.b_pid] for p in neg))


class Scoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cells = {(c.arm, c.style): c for c in lk.ablation(lk.ClassicalMatcher(), bootstrap=200)}

    def test_control_correction_removes_structural_inflation(self):
        # Per-request opaque tokens are all [PERSON_1]: a raw rate reports near-total linkage,
        # and the re-paired control shows it is structure, not identity (findings §6, arm E).
        c = self.cells[("C", "opaque_token")]
        self.assertGreater(c.lsr, 0.9)
        self.assertGreater(c.lsr_e, 0.9)
        self.assertLess(abs(c.advantage), 0.05)

    def test_no_substitution_is_the_upper_bound(self):
        for style in lk.STYLES:
            d = self.cells[("D", style)].advantage
            for arm in ("A", "B", "C"):
                self.assertLessEqual(self.cells[(arm, style)].advantage, d + 1e-9)

    def test_narrower_scope_lowers_advantage_for_this_attacker(self):
        tc = {a: self.cells[(a, "type_consistent")].advantage for a in "ABC"}
        self.assertGreater(tc["A"], tc["B"] + 0.3)
        self.assertGreater(tc["A"], tc["C"] + 0.3)

    def test_intervals_contain_their_estimates_and_counts_are_stated(self):
        for c in self.cells.values():
            self.assertLessEqual(c.adv_lo, c.advantage + 1e-9)
            self.assertGreaterEqual(c.adv_hi, c.advantage - 1e-9)
            self.assertEqual((c.n_pos, c.n_neg), (1000, 1000))
            self.assertEqual(set(c.tpr), set(lk.FPRS))


class Recording(unittest.TestCase):
    def test_a_fake_attacker_cannot_record(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = lk.main(["--record"])
        self.assertEqual(rc, 2)
        self.assertIn("pre-registered", err.getvalue())

    def test_the_llm_attacker_is_registered_and_not_runnable(self):
        a = lk.PreregisteredLLMAttacker("m", "v1", "prompt")
        self.assertFalse(a.is_fake)
        self.assertEqual(len(a.preregistration()["prompt_sha256"]), 64)
        with self.assertRaises(NotImplementedError):
            a.score("x", "y", "x", "y")


if __name__ == "__main__":
    unittest.main()
