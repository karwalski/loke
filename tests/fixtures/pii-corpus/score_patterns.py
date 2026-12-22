#!/usr/bin/env python3
"""Score loke's regex layer against the PII corpus (story AD1.2, partial).

What this measures, and what it does not
----------------------------------------
It reads the pattern strings **directly from
`packages/core/src/privacy/patterns.tk`**, all twenty-two that
`core.privacy.regex.getpatterns` registers (ten until RG1.7 and RG1.7a's
detectors were added to it, 2026-12-23), and evaluates them against the corpus
with Python's `re`, under toke's longest-match rule. It does not reimplement them, so it is not the stub-test
antipattern this project is trying to get away from.

**It is nonetheless not a measurement of loke.** Two limits, both material:

1. Python's regex engine is not toke's. Character-class handling, anchoring and
   greediness can differ, so a discrepancy here may be an engine difference
   rather than a pattern defect.
2. The regex layer is one of several. loke also runs NER and, optionally, a
   sidecar model. A recall figure for the regex layer alone is a floor, not
   loke's recall.

So the output is labelled `regex-layer-python-re` and must not be quoted as
loke's detection accuracy. The real figure requires the compiled detector and is
blocked on the toolchain migration. This exists to make the corpus useful now, to
prove the corpus discriminates, and to size the problem.

Scoring
-------
Entity-level, not token-level, and **recall-weighted**: a false negative leaks,
whereas a false positive only costs utility. Precision is reported as the utility
cost, never as the headline.

A detection counts as a true positive if it overlaps a labelled span at all. Exact
span matching is stricter and arguably more correct, so both are reported —
`docs/specifications/artifact-contract.md`-style precision about which rule is in
force matters, because the numbers differ.

Usage
-----
    python3 tests/fixtures/pii-corpus/generate.py            # write corpus.jsonl
    python3 tests/fixtures/pii-corpus/score_patterns.py
    python3 tests/fixtures/pii-corpus/score_patterns.py --record   # to results
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
PATTERNS_TK = REPO / "packages" / "core" / "src" / "privacy" / "patterns.tk"
CORPUS = HERE / "corpus.jsonl"

# Entity types the regex layer is actually responsible for. PERSON and the
# Australian identifiers with no pattern are NER's job or nobody's, so scoring
# the regex layer against them understates it; scoring loke as a whole without
# them overstates it. Both figures are therefore reported. The same set as
# tests/integration/test_detection_recall.tk's isregexaddressable (RG1.7, RG1.7a).
REGEX_ADDRESSABLE = {
    "EMAIL", "PHONE_AU", "PHONE_US", "CREDIT_CARD", "IP_V4",
    "AU_TFN", "AU_ABN", "SSN_US", "URL", "API_KEY",
    "AU_MEDICARE", "AU_BSB", "BANK_ACCOUNT", "AU_CRN", "PASSPORT",
    "DRIVER_LICENCE", "AU_SUPER_MEMBER", "UK_NHS_NUMBER", "UK_NINO",
    "UK_SORT_CODE", "UK_DRIVING_LICENCE", "SG_NRIC",
}

# The direct identifiers, as core.privacy.evaluation.isdirectidentifier names them. Used
# only for the parity line, which reports what test_detection_recall.tk reports.
DIRECT_IDENTIFIERS = {
    "PERSON", "EMAIL", "PHONE_AU", "PHONE_US", "AU_TFN", "SSN_US", "AU_MEDICARE",
    "PASSPORT", "DRIVER_LICENCE", "AU_CRN", "UK_NHS_NUMBER", "UK_NINO",
    "UK_DRIVING_LICENCE", "SG_NRIC",
}

# Pattern function name in patterns.tk -> corpus entity type. Every pattern
# core.privacy.regex.getpatterns registers (RG1.7 item 4, RG1.7a item 6).
PATTERN_TO_TYPE = {
    "patemail": "EMAIL",
    "patnhsnumber": "UK_NHS_NUMBER",
    "patphoneau": "PHONE_AU",
    "patphoneus": "PHONE_US",
    "patcreditcard": "CREDIT_CARD",
    "patipv4": "IP_V4",
    "patautfn": "AU_TFN",
    "patauabn": "AU_ABN",
    "patssnus": "SSN_US",
    "paturl": "URL",
    "patapikey": "API_KEY",
    "patmedicare": "AU_MEDICARE",
    "patbsb": "AU_BSB",
    "patbankaccount": "BANK_ACCOUNT",
    "patcrn": "AU_CRN",
    "patpassport": "PASSPORT",
    "patdriverlicence": "DRIVER_LICENCE",
    "patsupermember": "AU_SUPER_MEMBER",
    "patnino": "UK_NINO",
    "patsortcode": "UK_SORT_CODE",
    "patukdrivinglicence": "UK_DRIVING_LICENCE",
    "patnric": "SG_NRIC",
}

# Pattern function name -> the name core.privacy.regex.getpatterns registers it under,
# which is what every predicate in regex.tk is keyed on (digitrunpattern, contextpattern,
# letteredpattern, ...). The predicates below are keyed the same way, so a set copied
# from regex.tk can be compared with it by eye.
PATTERN_NAME = {
    "patemail": "email",
    "patnhsnumber": "uk_nhs_number",
    "patphoneau": "phone_au",
    "patphoneus": "phone_us",
    "patcreditcard": "credit_card",
    "patipv4": "ip_v4",
    "patautfn": "au_tfn",
    "patauabn": "au_abn",
    "patssnus": "ssn_us",
    "paturl": "url",
    "patapikey": "api_key",
    "patmedicare": "au_medicare",
    "patbsb": "au_bsb",
    "patbankaccount": "bank_account",
    "patcrn": "au_crn",
    "patpassport": "passport",
    "patdriverlicence": "driver_licence",
    "patsupermember": "au_super_member",
    "patnino": "uk_nino",
    "patsortcode": "uk_sort_code",
    "patukdrivinglicence": "uk_driving_licence",
    "patnric": "sg_nric",
}


def load_patterns() -> dict[str, str]:
    """Extract the pattern strings from the toke source, unmodified."""
    src = PATTERNS_TK.read_text(encoding="utf-8")
    found: dict[str, str] = {}
    for fn in PATTERN_TO_TYPE:
        m = re.search(rf'f={re.escape(fn)}\(\):str\{{\s*<"((?:[^"\\]|\\.)*)"', src)
        if not m:
            print(f"WARNING: could not extract {fn} from {PATTERNS_TK.name}", file=sys.stderr)
            continue
        raw = m.group(1)
        # toke source escapes backslashes for its own string literal; unescape
        # one level to recover the regex the engine actually receives.
        found[fn] = raw.replace("\\\\", "\\")
    return found


# ── The engine's match rule: leftmost, then LONGEST ──────────────────────────
#
# toke's engine takes the longest match at the leftmost position whatever the order of the
# alternatives (measured 2026-11-08, recorded at patterns.patdriverlicence). Python's `re`
# takes the FIRST alternative that matches. On the patterns in patterns.tk today the two
# were not seen to differ (2026-12-23: 20,000 random strings for each of the multi-
# alternative patterns, behind their context words, gave identical matches), because their
# alternatives are already ordered longest first; the engine's rule is mirrored anyway, so a
# pattern added with a shorter alternative first is scored as loke matches it. Each pattern
# is expanded into its flat alternatives (the groups multiplied out; the engine has no
# non-capturing groups, T-9) and, at each position, every alternative is tried and the
# longest match kept. Within one flat alternative `re`'s greedy match is taken as that
# alternative's longest.

def _split_alternatives(pat: str) -> list[list]:
    """Parse `pat` into alternatives, each a list of atoms: a str (literal regex text) or a
    list of alternatives (a group). Bracket classes and escapes are kept whole."""
    pos = 0

    def parse_alts() -> list[list]:
        nonlocal pos
        alts: list[list] = [[]]
        while pos < len(pat):
            c = pat[pos]
            if c == "|":
                alts.append([])
                pos += 1
            elif c == ")":
                return alts
            elif c == "(":
                pos += 1
                inner = parse_alts()
                if pos >= len(pat) or pat[pos] != ")":
                    raise ValueError(f"unbalanced group in {pat!r}")
                pos += 1
                # A quantifier on a group would change what multiplying out means.
                if pos < len(pat) and pat[pos] in "?*+{":
                    raise ValueError(f"quantified group in {pat!r} is not expanded")
                alts[-1].append(inner)
            elif c == "[":
                end = pos + 1
                if end < len(pat) and pat[end] == "]":
                    end += 1
                while end < len(pat) and pat[end] != "]":
                    end += 2 if pat[end] == "\\" else 1
                alts[-1].append(pat[pos:end + 1])
                pos = end + 1
            elif c == "\\":
                alts[-1].append(pat[pos:pos + 2])
                pos += 2
            else:
                alts[-1].append(c)
                pos += 1
        return alts

    out = parse_alts()
    if pos != len(pat):
        raise ValueError(f"unbalanced group in {pat!r}")
    return out


def _flatten(alts: list[list]) -> list[str]:
    flat: list[str] = []
    for seq in alts:
        partial = [""]
        for atom in seq:
            if isinstance(atom, str):
                partial = [p + atom for p in partial]
            else:
                partial = [p + q for p in partial for q in _flatten(atom)]
        flat.extend(partial)
    return flat


def flat_alternatives(pat: str) -> list[re.Pattern]:
    return [re.compile(a) for a in _flatten(_split_alternatives(pat))]


def findall_longest(text: str, alts: list[re.Pattern]) -> list[tuple[int, int]]:
    """str.findall as toke's engine answers it: left to right, non-overlapping, and at each
    position the longest match of any alternative."""
    out = []
    pos = 0
    n = len(text)
    while pos <= n:
        # The leftmost position at which any alternative matches.
        first = None
        for a in alts:
            m = a.search(text, pos)
            if m and m.end() > m.start() and (first is None or m.start() < first):
                first = m.start()
        if first is None:
            break
        best = first
        for a in alts:
            m = a.match(text, first)
            if m and m.end() > best:
                best = m.end()
        if best == first:
            pos = first + 1
            continue
        out.append((first, best))
        pos = best
    return out


# ── The post-match filters the shipped detector applies ──────────────────────
#
# IMPORTANT, and a genuine weakening of this instrument: the pattern strings above
# are READ from patterns.tk, so they are not reimplemented. The predicates below
# ARE reimplemented, from `packages/core/src/privacy/regex.tk` (`digitrunpattern`,
# `boundaryclear`, `tfnchecksumvalid`, and from RG1.7 and RG1.7a `contextpattern`,
# `contextstart`, `letterboundaryclear`, `medicarechecksumvalid`, `bsbvalid`,
# `nhschecksumvalid`, `ninovalid`, `sortcodevalid`, `ukdrivinglicencevalid`). That is the
# stub-test antipattern this file's header warns about, applied knowingly and for one
# reason: without them this script scores a detector that no longer exists, and a figure
# describing code that does not ship is worse than a figure with a stated caveat.
#
# So both are reported — unfiltered and filtered — and the delta is the filters'
# contribution. If the toke predicates change, these must be changed with them.
# tests/fixtures/pii-corpus/test_score_patterns.py holds the parity: the filtered scorer
# must reproduce, on the corpus, the figures test_detection_recall.tk measures with the
# compiled detector.
#
# Characters are judged as toke judges them: str.charat answers a byte, and a digit or a
# letter is ASCII only (regex.digitatindex, regex.letteratindex). Python's isdigit and
# isalpha accept other scripts, which the detector does not.

def _is_digit(text: str, i: int) -> bool:
    return 0 <= i < len(text) and "0" <= text[i] <= "9"


def _is_letter(text: str, i: int) -> bool:
    return 0 <= i < len(text) and ("A" <= text[i] <= "Z" or "a" <= text[i] <= "z")


# regex.contextonlypattern: the word in front is the whole of the validation.
CONTEXT_ONLY = {"au_crn", "passport", "driver_licence", "au_super_member", "sg_nric"}
# regex.ukpattern.
UK_PATTERNS = {"uk_nhs_number", "uk_nino", "uk_sort_code", "uk_driving_licence"}
# regex.digitrunpattern: a digit next to the match rejects it.
DIGIT_RUN = ({"au_tfn", "au_abn", "ssn_us", "credit_card", "phone_au", "phone_us", "ip_v4",
              "au_medicare", "au_bsb", "bank_account"} | CONTEXT_ONLY | UK_PATTERNS)
# regex.contextpattern: the match carries a context word the value does not.
CONTEXT = {"au_bsb", "bank_account", "uk_nhs_number", "uk_sort_code"} | CONTEXT_ONLY
# regex.letteredpattern: the identifier may begin with up to two letters.
LETTERED = {"passport", "driver_licence", "sg_nric", "au_super_member"}
# regex.letterafterpattern and regex.letterbeforepattern (RG1.7b).
LETTER_AFTER = {"au_tfn", "uk_nino", "uk_driving_licence", "sg_nric"}
LETTER_BEFORE = {"uk_nino", "uk_driving_licence"}

# Kept for readers of the PL1.10 note: the same set, keyed by pattern function name.
DIGIT_RUN_PATTERNS = {fn for fn, name in PATTERN_NAME.items() if name in DIGIT_RUN}

TFN_WEIGHTS = [1, 4, 3, 7, 5, 8, 6, 9, 10]
MEDICARE_WEIGHTS = [1, 3, 7, 9, 1, 3, 7, 9]


def boundary_clear(text: str, start: int, end: int) -> bool:
    """Mirrors regex.boundaryclear: no digit immediately either side of the match."""
    return not _is_digit(text, start - 1) and not _is_digit(text, end)


def letter_boundary_clear(name: str, text: str, start: int, end: int) -> bool:
    """Mirrors regex.letterboundaryclear."""
    if name in LETTER_AFTER and _is_letter(text, end):
        return False
    if name in LETTER_BEFORE and _is_letter(text, start - 1):
        return False
    return True


def digits_of(value: str) -> str:
    return "".join(c for c in value if "0" <= c <= "9")


def compact_upper(value: str) -> str:
    """Mirrors regex.compactupper: ASCII digits and letters, upper-cased."""
    return "".join(c for i, c in enumerate(value)
                   if _is_digit(value, i) or _is_letter(value, i)).upper()


def tfn_checksum_valid(value: str) -> bool:
    """Mirrors regex.tfnchecksumvalid: weighted sum mod 11, nine digits only."""
    digits = [int(c) for c in digits_of(value)]
    if len(digits) != 9:
        return False
    return sum(w * d for w, d in zip(TFN_WEIGHTS, digits)) % 11 == 0


def medicare_checksum_valid(value: str) -> bool:
    """Mirrors regex.medicarechecksumvalid: first digit 2-6, ninth = weighted 1,3,7,9 mod 10,
    an eleventh digit (the IRN) 1-9."""
    d = digits_of(value)
    if len(d) < 10 or len(d) > 11:
        return False
    if not "2" <= d[0] <= "6":
        return False
    if len(d) == 11 and d[10] == "0":
        return False
    total = sum(w * int(c) for w, c in zip(MEDICARE_WEIGHTS, d[:8]))
    return total % 10 == int(d[8])


def bsb_valid(value: str) -> bool:
    """Mirrors regex.bsbvalid: six digits, not the all-zero placeholder."""
    d = digits_of(value)
    return len(d) == 6 and d != "000000"


def nhs_checksum_valid(value: str) -> bool:
    """Mirrors regex.nhschecksumvalid: weights 10..2, check = 11 - sum mod 11, 11 -> 0, 10
    never issued."""
    d = digits_of(value)
    if len(d) != 10:
        return False
    total = sum(int(d[k]) * (10 - k) for k in range(9))
    check = 11 - total % 11
    if check == 11:
        check = 0
    return check != 10 and check == int(d[9])


def nino_valid(value: str) -> bool:
    """Mirrors regex.ninovalid (HMRC NIM39110)."""
    v = compact_upper(value)
    if len(v) != 9:
        return False
    never = "DFIQUV"
    if v[0] in never or v[1] in never or v[1] == "O":
        return False
    if v[:2] in {"BG", "GB", "KN", "NK", "NT", "TN", "ZZ"}:
        return False
    return "A" <= v[8] <= "D"


def sort_code_valid(value: str) -> bool:
    """Mirrors regex.sortcodevalid."""
    d = digits_of(value)
    return len(d) == 6 and d != "000000"


def uk_driving_licence_valid(value: str) -> bool:
    """Mirrors regex.ukdrivinglicencevalid (DVLA leaflet INS57P)."""
    v = compact_upper(value)
    if len(v) != 16:
        return False
    ok = _is_letter(v, 0)
    padded = False
    for i in range(1, 5):
        if v[i] == "9":
            padded = True
        elif padded or not _is_letter(v, i):
            ok = False
    for i in range(5, 11):
        if not _is_digit(v, i):
            ok = False
    if not ok:
        return False
    month = int(v[6:8])
    day = int(v[8:10])
    return ((1 <= month <= 12 or 51 <= month <= 62) and 1 <= day <= 31
            and _is_letter(v, 11) and (_is_letter(v, 12) or v[12] == "9"))


def uk_valid(name: str, value: str) -> bool:
    """Mirrors regex.ukvalid: true for every pattern it does not name."""
    if name == "uk_nhs_number":
        return nhs_checksum_valid(value)
    if name == "uk_nino":
        return nino_valid(value)
    if name == "uk_sort_code":
        return sort_code_valid(value)
    if name == "uk_driving_licence":
        return uk_driving_licence_valid(value)
    return True


def value_valid(name: str, value: str) -> bool:
    """The check rundetection applies after the boundaries, by pattern name."""
    if name == "au_tfn":
        return tfn_checksum_valid(value)
    if name == "au_medicare":
        return medicare_checksum_valid(value)
    if name == "au_bsb":
        return bsb_valid(value)
    return uk_valid(name, value)


def first_digit(value: str) -> int:
    """Mirrors regex.firstdigit: the offset of the first digit, or the length."""
    for i in range(len(value)):
        if _is_digit(value, i):
            return i
    return len(value)


def context_start(name: str, value: str) -> int:
    """Mirrors regex.contextstart: the first digit, or for a lettered pattern up to two
    letters before it when those letters start a token."""
    first = first_digit(value)
    at = first
    if name in LETTERED:
        for _ in range(2):
            if at > 0 and _is_letter(value, at - 1):
                at -= 1
        if _is_letter(value, at - 1):
            at = first
    return at


_COMPILED: dict[str, list[re.Pattern]] = {}


def _alternatives(pat: str) -> list[re.Pattern]:
    if pat not in _COMPILED:
        _COMPILED[pat] = flat_alternatives(pat)
    return _COMPILED[pat]


def detect(text: str, patterns: dict[str, str], filters: bool = True) -> list[dict]:
    """Run every pattern, as regex.rundetection does, and collect spans.

    With `filters=False` this is the raw patterns under the engine's match rule, with no
    boundary, context or check-digit step: the pre-PL1.10 detector for the ten patterns
    the 2026-09-19 figures in docs/metrics-baseline.md describe.
    """
    out = []
    for fn, pat in patterns.items():
        name = PATTERN_NAME[fn]
        try:
            alts = _alternatives(pat)
        except (re.error, ValueError) as e:
            print(f"WARNING: {fn} is not valid in Python re: {e}", file=sys.stderr)
            continue
        cursor = 0
        for mstart, mend in findall_longest(text, alts):
            raw = text[mstart:mend]
            # rundetection recovers the span by locating the value from a cursor (PL1.7),
            # not from the engine; mirrored, so a repeated value is placed as loke places it.
            found = text.find(raw, cursor)
            start, end, spanned = 0, 0, False
            if found >= 0:
                start, end, spanned = found, found + len(raw), True
                cursor = end
            value = raw
            if filters and name in CONTEXT:
                skip = context_start(name, raw)
                value = raw[skip:]
                if spanned:
                    start += skip
            if filters:
                keep = True
                if spanned:
                    if name in DIGIT_RUN:
                        keep = boundary_clear(text, start, end)
                    if keep:
                        keep = letter_boundary_clear(name, text, start, end)
                if keep:
                    keep = value_valid(name, value)
                if not keep:
                    continue
            out.append({
                "type": PATTERN_TO_TYPE[fn],
                "pattern": fn,
                "value": value,
                "start": start,
                "end": end,
            })
    return out


# ── Parity with the compiled detector's scorer ───────────────────────────────
#
# test_detection_recall.tk scores rx.detect with core.privacy.evaluation, whose units differ
# from score() below: detections are counted as merged REGIONS (overlapping detections are
# one masked region, evaluation.mergedetections) and a region is spurious when it overlaps no
# labelled real PII; a labelled span is placed by locating its value in the text
# (evaluation.placelabel). toke_parity() counts exactly that, so its line can be compared
# with the test's `AD1.2 layer=regex ...` line figure for figure.

def _place(text: str, e: dict) -> tuple[int, int]:
    at = text.find(e["value"]) if e.get("value") else -1
    if at >= 0:
        return at, at + len(e["value"])
    return e["start"], e["end"]


def _merge(dets: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """evaluation.mergedetections: each detection absorbs every kept span it overlaps."""
    kept: list[tuple[int, int]] = []
    for ds, de in dets:
        cs, ce = ds, de
        rest = []
        for s, e in kept:
            if s < ce and cs < e:
                cs, ce = min(cs, s), max(ce, e)
            else:
                rest.append((s, e))
        kept = rest + [(cs, ce)]
    return kept


def _covered(spans, start: int, end: int) -> bool:
    return any(s < end and start < e for s, e in spans)


def toke_parity(corpus: list[dict], patterns: dict[str, str]) -> dict:
    t = {"labelled": 0, "matched": 0, "directlabelled": 0, "directmatched": 0,
         "regions": 0, "spurious": 0, "exact": 0, "texts": 0}
    for case in corpus:
        text = case["text"]
        if not text:
            continue
        t["texts"] += 1
        real = [e for e in case["entities"]
                if e["type"] and e["type"] != "NOT_PII" and e["start"] >= 0 and e["end"] > e["start"]]
        scored = [e for e in real if e["expected_detected"] and e["type"] in REGEX_ADDRESSABLE]
        realspans = [_place(text, e) for e in real]
        dets = [(d["start"], d["end"]) for d in detect(text, patterns)]
        for e in scored:
            s, en = _place(text, e)
            hit = _covered(dets, s, en)
            t["labelled"] += 1
            t["matched"] += hit
            if e["type"] in DIRECT_IDENTIFIERS:
                t["directlabelled"] += 1
                t["directmatched"] += hit
            t["exact"] += any(ds == s and de == en for ds, de in dets)
        merged = _merge(dets)
        t["regions"] += len(merged)
        t["spurious"] += sum(1 for s, e in merged if not _covered(realspans, s, e))
    return t


def _bp(num: int, den: int) -> int:
    """evaluation.ratiobp: basis points, rounded half up, integer arithmetic."""
    return ((num * 10000) + den // 2) // den if den else 0


def bplabel(bp: int) -> str:
    return f"{bp // 100}.{bp % 100:02d}%"


def parity_line(t: dict) -> str:
    """The figures in the order evaluation.scoreline prints them."""
    return (f"layer=regex recall={bplabel(_bp(t['matched'], t['labelled']))} "
            f"matched={t['matched']} labelled={t['labelled']} "
            f"direct_recall={bplabel(_bp(t['directmatched'], t['directlabelled']))} "
            f"direct_matched={t['directmatched']} direct_labelled={t['directlabelled']} "
            f"precision={bplabel(_bp(t['regions'] - t['spurious'], t['regions']))} "
            f"detections={t['regions']} false_positives={t['spurious']}")


def overlaps(a: dict, b: dict) -> bool:
    return a["start"] < b["end"] and b["start"] < a["end"]


def score(corpus: list[dict], patterns: dict[str, str], filters: bool = True) -> dict:
    # Recall is computed only over entities loke claims to detect. Entities with
    # expected_detected false are counted separately, because scoring loke
    # against types it has no detector for would conflate two different problems.
    tp_overlap = tp_exact = fn_missed = 0
    tp_addressable = fn_addressable = 0
    fp = 0
    undetectable_total = undetectable_found = 0
    per_type: dict[str, dict[str, int]] = {}
    fp_by_pattern: dict[str, int] = {}

    for case in corpus:
        text = case["text"]
        dets = detect(text, patterns, filters)
        labelled = case["entities"]

        claimed = [e for e in labelled if e["expected_detected"] and e["type"] != "NOT_PII"]
        unclaimed = [e for e in labelled if not e["expected_detected"] and e["type"] != "NOT_PII"]
        must_not = [e for e in labelled if e["type"] == "NOT_PII"]

        for e in claimed:
            t = per_type.setdefault(e["type"], {"tp": 0, "fn": 0})
            hit = [d for d in dets if overlaps(d, e)]
            addressable = e["type"] in REGEX_ADDRESSABLE
            if hit:
                tp_overlap += 1
                t["tp"] += 1
                if addressable:
                    tp_addressable += 1
                if any(d["start"] == e["start"] and d["end"] == e["end"] for d in hit):
                    tp_exact += 1
            else:
                fn_missed += 1
                t["fn"] += 1
                if addressable:
                    fn_addressable += 1

        for e in unclaimed:
            undetectable_total += 1
            if any(overlaps(d, e) for d in dets):
                undetectable_found += 1

        # A detection is a false positive if it overlaps nothing that should be
        # detected. Overlapping a NOT_PII span is the clearest case.
        for d in dets:
            if any(overlaps(d, e) for e in claimed + unclaimed):
                continue
            fp += 1
            fp_by_pattern[d["pattern"]] = fp_by_pattern.get(d["pattern"], 0) + 1

    recall = tp_overlap / (tp_overlap + fn_missed) if (tp_overlap + fn_missed) else 0.0
    recall_exact = tp_exact / (tp_overlap + fn_missed) if (tp_overlap + fn_missed) else 0.0
    precision = tp_overlap / (tp_overlap + fp) if (tp_overlap + fp) else 0.0

    denom_addr = tp_addressable + fn_addressable
    return {
        "recall_regex_addressable": (tp_addressable / denom_addr) if denom_addr else 0.0,
        "regex_addressable_total": denom_addr,
        "regex_addressable_missed": fn_addressable,
        "recall_overlap": recall,
        "recall_exact_span": recall_exact,
        "precision_overlap": precision,
        "true_positives": tp_overlap,
        "false_negatives": fn_missed,
        "false_positives": fp,
        "per_type": per_type,
        "false_positives_by_pattern": fp_by_pattern,
        "undetectable_entities": undetectable_total,
        "undetectable_incidentally_matched": undetectable_found,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=pathlib.Path, default=CORPUS)
    ap.add_argument("--record", action="store_true",
                    help="write the result through benchmarks/lib/result.py")
    args = ap.parse_args()

    if not args.corpus.is_file():
        print(f"corpus not found at {args.corpus} — run generate.py first", file=sys.stderr)
        return 1

    corpus = [json.loads(l) for l in args.corpus.read_text().splitlines() if l.strip()]
    patterns = load_patterns()
    print(f"extracted {len(patterns)} of {len(PATTERN_TO_TYPE)} patterns from {PATTERNS_TK.name}\n")

    r = score(corpus, patterns)
    parity = toke_parity(corpus, patterns)

    print("Regex layer only, Python re engine — NOT loke's detection accuracy")
    print("-" * 66)
    print(f"  recall, regex-addressable types only   {r['recall_regex_addressable']:.3f}   "
          f"({r['regex_addressable_total'] - r['regex_addressable_missed']}"
          f"/{r['regex_addressable_total']})")
    print(f"    ^ the fair figure for this layer: excludes PERSON and the")
    print(f"      identifiers with no pattern at all")
    print()
    print(f"  recall, all claimed types              {r['recall_overlap']:.3f}   "
          f"({r['true_positives']} found, {r['false_negatives']} missed)")
    print(f"    ^ the floor for loke as a whole: the layers that would cover")
    print(f"      the remainder are not running here")
    print(f"  recall (exact span)     {r['recall_exact_span']:.3f}")
    print(f"  precision (overlap)     {r['precision_overlap']:.3f}   "
          f"({r['false_positives']} false positives)")
    print()
    print("  Per type (of the types loke claims to detect):")
    for t, c in sorted(r["per_type"].items()):
        tot = c["tp"] + c["fn"]
        print(f"    {t:<14} recall {c['tp']}/{tot}")
    print()
    if r["false_positives_by_pattern"]:
        print("  False positives by pattern — these cost precision:")
        for p, n in sorted(r["false_positives_by_pattern"].items(), key=lambda kv: -kv[1]):
            print(f"    {p:<14} {n}")
        print()
    print(f"  Entities of types with no detector: {r['undetectable_entities']} "
          f"({r['undetectable_incidentally_matched']} matched incidentally by "
          f"another pattern)")
    print()
    print("Parity with test_detection_recall.tk (the compiled detector, scored by")
    print("core.privacy.evaluation: merged regions, labels placed by value):")
    print(f"  {parity_line(parity)} texts={parity['texts']}")
    print(f"  recall (exact span) = {bplabel(_bp(parity['exact'], parity['labelled']))}")
    print()
    print("Interpretation: recall is the metric that matters here, because a missed")
    print("entity leaves the device. Precision is the utility cost of achieving it.")

    if args.record:
        sys.path.insert(0, str(REPO))
        from benchmarks.lib.result import Measurement, write
        for metric, value in (("pii_recall_regex_addressable", r["recall_regex_addressable"]),
                              ("pii_recall_all_claimed_types", r["recall_overlap"]),
                              ("pii_precision_overlap", r["precision_overlap"])):
            write(Measurement(
                metric=metric, value=round(value, 4), units="ratio",
                workload=f"pii-corpus-{len(corpus)}-cases", n=r["true_positives"] + r["false_negatives"],
                arm="regex-layer-python-re",
                caveat="Regex layer only, evaluated with Python's re engine rather than "
                       "toke's. Not loke's detection accuracy: other layers are not "
                       "included and engine behaviour may differ.",
            ))
        print("\nrecorded to benchmarks/results/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
