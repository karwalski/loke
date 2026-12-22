#!/usr/bin/env python3
"""score_patterns.py against the compiled detector (RG1.7 item 4, RG1.7a item 6).

score_patterns.py reads every pattern string from packages/core/src/privacy/patterns.tk and
reimplements the post-match steps of packages/core/src/privacy/regex.tk. A reimplementation
can drift from what it mirrors, so this holds it to two things:

1. The predicates answer the vectors the toke unit tests assert for the production ones
   (tests/unit/privacy/test_au_identifiers.tk, test_uk_sg_identifiers.tk, test_regex.tk,
   test_identity_documents.tk), with the same expected answer.
2. On the corpus, the scorer's parity line equals the line test_detection_recall.tk printed
   when it scored rx.detect, the compiled detector, on the same corpus (seed 20260919,
   156 cases), MEASURED 2026-12-23 at toke v3.2.0 and copied below. If the corpus or a
   pattern changes, both sides change: rerun scripts/run_tests.sh on
   tests/integration/test_detection_recall.tk and copy its `AD1.2 layer=regex` line here.
   A mismatch means the Python mirror no longer describes loke.

Run: python3 tests/fixtures/pii-corpus/test_score_patterns.py (the gate runs it after it
regenerates corpus.jsonl).
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import unittest

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("score_patterns", HERE / "score_patterns.py")
sp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sp)

# test_detection_recall.tk's output on the 156-case corpus, rx.detect at toke v3.2.0,
# 2026-12-23 (scripts/run_tests.sh, BUILDDIR /tmp/loke-tests-w145).
TOKE_LINE = ("layer=regex recall=100.00% matched=151 labelled=151 direct_recall=100.00% "
             "direct_matched=97 direct_labelled=97 precision=93.79% detections=161 "
             "false_positives=10")
TOKE_EXACT = "94.70%"
TOKE_TEXTS = 156


class Predicates(unittest.TestCase):
    def test_tfn(self):
        self.assertTrue(sp.tfn_checksum_valid("123 456 782"))
        self.assertTrue(sp.tfn_checksum_valid("123-456-782"))
        self.assertFalse(sp.tfn_checksum_valid("123 456 789"))

    def test_medicare(self):
        self.assertTrue(sp.medicare_checksum_valid("2123 45670 1"))
        self.assertTrue(sp.medicare_checksum_valid("21234567012"))
        self.assertFalse(sp.medicare_checksum_valid("2123456711"))
        self.assertFalse(sp.medicare_checksum_valid("2223456701"))
        self.assertFalse(sp.medicare_checksum_valid("7123456751"))
        self.assertFalse(sp.medicare_checksum_valid("21234567010"))
        self.assertFalse(sp.medicare_checksum_valid("212345670"))

    def test_bsb_and_sort_code(self):
        self.assertTrue(sp.bsb_valid("062-000"))
        self.assertFalse(sp.bsb_valid("000-000"))
        self.assertTrue(sp.sort_code_valid("20-00-00"))
        self.assertFalse(sp.sort_code_valid("00-00-00"))

    def test_nhs(self):
        self.assertTrue(sp.nhs_checksum_valid("9434765919"))
        self.assertTrue(sp.nhs_checksum_valid("943 476 5919"))
        self.assertFalse(sp.nhs_checksum_valid("9434765918"))
        self.assertFalse(sp.nhs_checksum_valid("943476591"))

    def test_nino(self):
        self.assertTrue(sp.nino_valid("AB123456C"))
        self.assertTrue(sp.nino_valid("AB 12 34 56 C"))
        self.assertFalse(sp.nino_valid("AV123456C"))   # V is never second
        self.assertFalse(sp.nino_valid("DA123456C"))   # D is never first
        self.assertFalse(sp.nino_valid("AO123456C"))   # O is never second
        self.assertFalse(sp.nino_valid("TN123456C"))   # unused prefix
        self.assertFalse(sp.nino_valid("GB123456C"))
        self.assertFalse(sp.nino_valid("AB123456E"))   # suffix A-D

    def test_uk_driving_licence(self):
        self.assertTrue(sp.uk_driving_licence_valid("MORGA657054SM9IJ"))
        self.assertTrue(sp.uk_driving_licence_valid("MORGA 657054 SM 9IJ"))
        self.assertFalse(sp.uk_driving_licence_valid("MORGA600054SM9IJ"))  # month 00
        self.assertFalse(sp.uk_driving_licence_valid("MORGA6570549M9IJ"))  # first initial a 9
        self.assertFalse(sp.uk_driving_licence_valid("MORGA657054SM9I"))   # fifteen
        self.assertFalse(sp.uk_driving_licence_valid("MO9GA657054SM9IJ"))  # letter after a 9

    def test_context_start(self):
        # The identifier, not its words, and the walk-back over a token's own letters only.
        self.assertEqual("BSB 062-000"[sp.context_start("au_bsb", "BSB 062-000"):], "062-000")
        v = "passport number PA1234567"
        self.assertEqual(v[sp.context_start("passport", v):], "PA1234567")
        v = "member number87654321"
        self.assertEqual(v[sp.context_start("au_super_member", v):], "87654321")

    def test_letter_boundary(self):
        text = "part 984593866N"
        start = text.index("9")
        self.assertFalse(sp.letter_boundary_clear("au_tfn", text, start, start + 9))
        text = "ZAB123456C"
        self.assertFalse(sp.letter_boundary_clear("uk_nino", text, 1, 10))


class EngineRule(unittest.TestCase):
    def test_longest_alternative_wins(self):
        # toke's engine: the longest match whatever the order of the alternatives. Python's
        # re alone takes the first ("a").
        alts = sp.flat_alternatives("a|ab|[0-9]{2}|[0-9]{2}-[0-9]")
        text = "xab 12-3"
        self.assertEqual([text[s:e] for s, e in sp.findall_longest(text, alts)], ["ab", "12-3"])

    def test_licence_value_is_the_number(self):
        pats = sp.load_patterns()
        text = "driver licence number 123 456 7890 please"
        dets = [d for d in sp.detect(text, pats) if d["type"] == "DRIVER_LICENCE"]
        self.assertEqual([d["value"] for d in dets], ["123 456 7890"])

    def test_groups_are_multiplied_out(self):
        flat = sp._flatten(sp._split_alternatives("a(b|c)d|[(]e"))
        self.assertEqual(flat, ["abd", "acd", "[(]e"])


class Parity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        corpus_path = HERE / "corpus.jsonl"
        if not corpus_path.is_file():
            raise unittest.SkipTest("corpus.jsonl not generated: run generate.py first")
        cls.corpus = [json.loads(l) for l in corpus_path.read_text().splitlines() if l.strip()]
        cls.patterns = sp.load_patterns()

    def test_every_registered_pattern_is_read(self):
        self.assertEqual(set(self.patterns), set(sp.PATTERN_TO_TYPE))
        self.assertEqual(len(self.patterns), 22)

    def test_figures_equal_the_compiled_detectors(self):
        t = sp.toke_parity(self.corpus, self.patterns)
        self.assertEqual(t["texts"], TOKE_TEXTS)
        self.assertEqual(sp.parity_line(t), TOKE_LINE)
        self.assertEqual(sp.bplabel(sp._bp(t["exact"], t["labelled"])), TOKE_EXACT)

    def test_false_positives_by_pattern(self):
        # The scorer's own breakdown of the ten false positives counted above, measured
        # 2026-12-23: the compiled test reports the total only, so the split is held here as
        # a measured value whose change is reviewed, not as a parity claim.
        fp = sp.score(self.corpus, self.patterns)["false_positives_by_pattern"]
        self.assertEqual(fp, {"patssnus": 6, "patcreditcard": 4})


if __name__ == "__main__":
    unittest.main()
