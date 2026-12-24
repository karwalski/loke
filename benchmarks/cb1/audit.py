# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""The annotation-error pre-emption: a stratified audit sample and raw/audited reporting (CB1.4).

`docs/specifications/correctness-benchmark.md` section 7.5. Published benchmarks carry large
annotation-error rates (Jin, Choi, Zhu, Kang, arXiv:2601.08778 v3 = PVLDB Vol 19 No 5, cited as
primary over the CIDR 2026 workshop precursor). CB1's comparison is within-benchmark and paired,
so a wrong gold label is a shared confound that largely cancels in the difference. This module
makes the rules mechanical:

  N1  the headline is the paired delta; `report` has no absolute accuracy in it
  N2  `draw` takes a stratified random sample of about 100 items from a recorded seed; every
      sampled item gets a per-item verdict, and `report` publishes the verdicts, not a rate
  N3  the primary comparison is reported on the raw set and on the audited subset, separately,
      each with its N
  N4  `absolute` is the one way to print an absolute figure, and it carries the cancellation
      argument with it
  F3  the sample is drawn, and its record timestamped and digested, before any result is
      inspected; `report` refuses a sample drawn after the first scoring run, or one whose
      record has changed

Strata default to each item's first DABench concept category (the concept axis, section 4.1),
with proportional allocation by largest remainder; `draw` takes another stratum function.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from benchmarks.cb1 import harness as hn
from benchmarks.cb1 import items as it

SAMPLE_SIZE = 100
VERDICTS = ("label_correct", "label_wrong", "ambiguous", "unanswerable")
SOURCE = "Jin, Choi, Zhu, Kang, arXiv:2601.08778 v3 = PVLDB Vol 19 No 5"
CANCELLATION = (
    "This comparison is within-benchmark and paired: the same question, the same data, two "
    "disclosure regimes. An item with a wrong gold label is wrong for both arms alike and "
    "contributes to neither discordant cell unless the arms differ on it for another reason, so "
    "annotation errors largely cancel in the paired difference. They do not cancel in an "
    "absolute figure, which is therefore not comparable with any leaderboard number "
    f"({SOURCE}).")


class AuditError(ValueError):
    """An audit that does not meet section 7.5 or F3."""


def first_concept(item: it.Item) -> str:
    return item.concepts[0] if item.concepts else "unrecorded"


@dataclass(frozen=True)
class Sample:
    seed: int
    stratifier: str
    allocation: tuple[tuple[str, int, int], ...]   # (stratum, items in it, drawn from it)
    item_ids: tuple[str, ...]
    items_snapshot: str
    drawn_at: str

    def record(self) -> dict:
        return {"seed": self.seed, "stratifier": self.stratifier,
                "allocation": [list(a) for a in self.allocation],
                "item_ids": list(self.item_ids), "items_snapshot": self.items_snapshot,
                "drawn_at": self.drawn_at}

    @property
    def digest(self) -> str:
        blob = json.dumps(self.record(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _allocate(sizes: dict[str, int], total: int, want: int) -> dict[str, int]:
    """Proportional allocation by largest remainder; ties go to the stratum named first."""
    want = min(want, total)
    quotas = {s: n * want / total for s, n in sizes.items()}
    alloc = {s: int(q) for s, q in quotas.items()}
    short = want - sum(alloc.values())
    for s in sorted(sizes, key=lambda s: (-(quotas[s] - alloc[s]), s))[:short]:
        alloc[s] += 1
    return alloc


def draw(snapshot: it.Snapshot, seed: int, size: int = SAMPLE_SIZE,
         stratum: Callable[[it.Item], str] = first_concept, now: str | None = None) -> Sample:
    """Draw the audit sample from item ids and strata alone: no result is an input (F3)."""
    strata: dict[str, list[str]] = {}
    for item in snapshot.items:
        strata.setdefault(stratum(item), []).append(item.item_id)
    alloc = _allocate({s: len(v) for s, v in strata.items()}, len(snapshot.items), size)
    rng = random.Random(seed)
    chosen: list[str] = []
    for s in sorted(strata):
        chosen += rng.sample(sorted(strata[s]), alloc[s])
    order = {i.item_id: k for k, i in enumerate(snapshot.items)}
    return Sample(
        seed=seed, stratifier=getattr(stratum, "__name__", "custom"),
        allocation=tuple((s, len(strata[s]), alloc[s]) for s in sorted(strata)),
        item_ids=tuple(sorted(chosen, key=order.__getitem__)),
        items_snapshot=snapshot.digest,
        drawn_at=now or datetime.now(timezone.utc).isoformat())


@dataclass(frozen=True)
class Verdict:
    """One hand-audited item. Anything but label_correct needs a note saying why."""

    item_id: str
    verdict: str
    auditor: str
    note: str = ""
    corrected_answers: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.verdict not in VERDICTS:
            raise AuditError(f"verdict {self.verdict!r} is not one of {VERDICTS}")
        if not self.auditor.strip():
            raise AuditError(f"item {self.item_id}: the verdict names no auditor")
        if self.verdict != "label_correct" and not self.note.strip():
            raise AuditError(f"item {self.item_id}: a {self.verdict} verdict needs a note")


def audited_subset(sample: Sample, verdicts: list[Verdict]) -> list[str]:
    """The sampled items whose gold label the audit found correct."""
    ok = {v.item_id for v in verdicts if v.verdict == "label_correct"}
    return [i for i in sample.item_ids if i in ok]


def _check(sample: Sample, recorded_digest: str, verdicts: list[Verdict],
           first_scored_at: str) -> None:
    if sample.digest != recorded_digest:
        raise AuditError("the sample differs from the one recorded when it was drawn (F3)")
    if not sample.drawn_at < first_scored_at:
        raise AuditError(f"the sample was drawn at {sample.drawn_at}, not before the first "
                         f"scoring run at {first_scored_at} (F3)")
    by_id: dict[str, Verdict] = {}
    for v in verdicts:
        if v.item_id not in sample.item_ids:
            raise AuditError(f"item {v.item_id} was audited but is not in the sample")
        if v.item_id in by_id:
            raise AuditError(f"item {v.item_id} has two verdicts")
        by_id[v.item_id] = v
    missing = [i for i in sample.item_ids if i not in by_id]
    if missing:
        raise AuditError(f"{len(missing)} sampled items have no verdict, first {missing[0]}")


def report(correct: dict[str, dict[str, bool]], sample: Sample, recorded_digest: str,
           verdicts: list[Verdict], first_scored_at: str) -> dict:
    """Paired comparisons on the raw set and on the audited subset, separately (N1, N3).

    `correct` is arm -> item id -> correctness for one run index and condition, as
    `reformat.correct_by_arm` gives it. The audit is published per item (N2).
    """
    _check(sample, recorded_digest, verdicts, first_scored_at)
    subset = audited_subset(sample, verdicts)
    counts = {k: sum(1 for v in verdicts if v.verdict == k) for k in VERDICTS}
    return {
        "headline": "paired deltas (N1); absolute accuracies are not the result",
        "raw": {"n": len(next(iter(correct.values()))), "comparisons": hn.compare(correct)},
        "audited": {"n": len(subset), "comparisons": hn.compare(correct, subset=subset)},
        "audit": {
            "sample": sample.record(), "sample_digest": recorded_digest,
            "verdict_counts": counts,
            "items": [{"item_id": v.item_id, "verdict": v.verdict, "auditor": v.auditor,
                       "note": v.note, "corrected_answers": [list(p) for p in v.corrected_answers]}
                      for v in sorted(verdicts, key=lambda v: sample.item_ids.index(v.item_id))],
        },
        "cancellation_argument": CANCELLATION,
        "source": SOURCE,
    }


def absolute(label: str, correct_count: int, n: int) -> str:
    """The only form an absolute accuracy is printed in: with its N and the cancellation (N4)."""
    if n <= 0:
        raise AuditError("an absolute figure needs its N")
    return (f"{label}: {correct_count}/{n} correct ({correct_count / n:.1%}). "
            f"Not a leaderboard figure. {CANCELLATION}")
