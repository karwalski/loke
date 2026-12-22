# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Closed-form answer matching for the CB1 correctness benchmark (story CB1.2).

DABench answers are written in its template, `@answer_name[value]`, one per sub-question, and an
item counts only when every sub-question is right (section 4.1 of
`docs/specifications/correctness-benchmark.md`). The rule implemented here:

  - every `@name[value]` in the text is read; where a name appears twice, the last one counts
  - a value matches its gold value when the two are equal after trimming whitespace, or when
    both read as numbers and differ by less than 1e-6

This is the rule as this harness states it. It has not yet been compared line by line with the
evaluator in DABench's own repository (CB1.2's Not done list); until it has, a score from it is
not "DABench's scorer". The same function scores every arm, with and without the reformat step.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from benchmarks.cb1.items import Item

ANSWER = re.compile(r"@(\w+)\[(.*?)\]", re.S)
TOLERANCE = 1e-6


def extract(text: str) -> dict[str, str]:
    """Every `@name[value]` in `text`; a repeated name keeps its last value."""
    return {name: value for name, value in ANSWER.findall(text or "")}


def values_equal(got: str, want: str) -> bool:
    a, b = got.strip(), want.strip()
    if a == b:
        return True
    try:
        return abs(float(a) - float(b)) < TOLERANCE
    except ValueError:
        return False


@dataclass(frozen=True)
class ItemScore:
    correct: bool           # every sub-question right
    readable: bool          # every answer name present in template form
    subs: tuple[tuple[str, bool], ...]


def score(text: str, item: Item) -> ItemScore:
    found = extract(text)
    subs = tuple((name, name in found and values_equal(found[name], want))
                 for name, want in item.answers)
    return ItemScore(
        correct=all(ok for _, ok in subs),
        readable=all(name in found for name, _ in item.answers),
        subs=subs,
    )


def template_of(answers) -> str:
    """The gold answers written in the template, as a correct response would be."""
    return " ".join(f"@{name}[{value}]" for name, value in answers)
