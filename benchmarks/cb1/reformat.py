# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""The CB1 output contract: two published stages, applied symmetrically (story CB1.2a).

`docs/specifications/correctness-benchmark.md` sections 6.4 and 6.5. DABench reformats model
output into its `@name[value]` template with a separate model, and that step is worth up to 32
accuracy points (section 6.2, cited from the findings, not measured here). If it is applied to
one arm and not another, the experiment measures format compliance. So:

Stage 1 (`stage1`) renders every arm's output to a common intermediate form, a plain-text answer
statement, with no model, no heuristic parser and no per-item rule (O1). Arms A and B: the
identity on the model's text. Arm C: one fixed template over the locally computed values,
`STAGE1_C_TEMPLATE`, which deliberately does NOT write the `@name[value]` template, so arm C's
parseability ends here (O2, T2). An output scored as a loss (context failure, rejection after
the budget, inexpressible, model error) renders to the empty string.

Stage 2 (`Reformatter`) is one reformat model with one prompt and one decoding configuration,
identified by a SHA-256 digest of all of them (O3). It is applied to every output of every arm,
including text already in template form: there is no bypass (O4). Its only inputs are the
intermediate text and the item's question and answer format; it has no parameter for the arm,
the artifact, the schema or the data, and a prompt template that names one is refused (O5).
Every call is recorded verbatim (O6).

`score` scores every output both ways (O7) and `table` reports, per arm, accuracy with and
without stage 2, the reformat delta (O8) and the format-compliance rate (O10), and applies the
pre-registered 5 percentage point symmetry gate (O9). A stage-2 digest other than the frozen one
voids the run (O12, Z2).
"""

from __future__ import annotations

import hashlib
import json
import string
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Callable

from benchmarks.cb1 import harness as hn
from benchmarks.cb1 import items as it
from benchmarks.cb1 import scoring
from benchmarks.lib import result

STAGE1_C_TEMPLATE = "The computed result is: {pairs}."
STAGE1_C_PAIR = "{label} = {value}"
SYMMETRY_MARGIN = Fraction(5, 100)        # O9, pre-registered: 5 percentage points
LOSSES = ("context_failure", "rejected", "inexpressible", "model_error")
STAGE2_FIELDS = {"question", "format", "response"}

FRAMING = ("Arm C's data flow (schema out, artifact back, executed locally) is not novel: it is "
           "how text-to-SQL benchmarks work and it ships in commercial products. This measures "
           "the cost of strict no-custody on one benchmark and one model, not loke's correctness "
           "in general (spec 1.1, 9.3 P4, P5).")


def stage1(output: hn.ArmOutput) -> str:
    """The common intermediate form of one arm output. Deterministic and model-free (O1)."""
    if output.status in LOSSES:
        return ""
    if output.arm in ("A", "B"):
        return output.text
    if output.result is None:
        return ""
    pairs = "; ".join(STAGE1_C_PAIR.format(label=k, value=v) for k, v in output.result.values)
    return STAGE1_C_TEMPLATE.format(pairs=pairs)


@dataclass(frozen=True)
class Stage2Call:
    """One stage-2 call, verbatim (O6)."""

    prompt: str
    output: str


@dataclass
class Reformatter:
    """The single frozen reformat step (O3). `model` takes a prompt and returns text."""

    model: Callable[[str], str]
    model_id: str
    model_version: str
    prompt_template: str
    decoding: tuple[tuple[str, object], ...]
    calls: list[Stage2Call] = field(default_factory=list)

    def __post_init__(self) -> None:
        names = {f for _, f, _, _ in string.Formatter().parse(self.prompt_template) if f}
        extra = names - STAGE2_FIELDS
        if extra:
            raise ValueError(f"the stage-2 prompt may use only {sorted(STAGE2_FIELDS)}; it names "
                             f"{sorted(extra)} (O5: it never sees the arm, artifact, schema or data)")
        if "response" not in names:
            raise ValueError("the stage-2 prompt must carry {response}")

    @property
    def digest(self) -> str:
        blob = json.dumps({"model": self.model_id, "model_version": self.model_version,
                           "prompt": self.prompt_template,
                           "decoding": [list(p) for p in self.decoding]},
                          sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def apply(self, intermediate: str, item: it.Item) -> str:
        prompt = self.prompt_template.format(question=item.question, format=item.answer_format,
                                             response=intermediate)
        out = self.model(prompt)
        self.calls.append(Stage2Call(prompt, out))
        return out


@dataclass(frozen=True)
class Scored:
    item_id: str
    arm: str
    run: int
    intermediate: str
    reformatted: str
    correct_off: bool
    correct_on: bool
    compliant: bool          # the scorer could read the intermediate form without stage 2


def score(snapshot: it.Snapshot, outputs: dict[tuple[int, str], list[hn.ArmOutput]],
          reformatter: Reformatter, frozen_digest: str, config: hn.Config | None = None,
          ) -> dict[tuple[int, str], list[Scored]]:
    """Score every output with and without stage 2 (O7). Loss outputs are incorrect both ways."""
    if reformatter.digest != frozen_digest:
        raise hn.VoidRun("Z2", "the stage-2 reformat step differs from the frozen one")
    if config is not None and config.stage2_digest != frozen_digest:
        raise hn.VoidRun("Z2", "the pre-registered stage-2 digest is not the one scored with")
    by_id = {i.item_id: i for i in snapshot.items}
    scored: dict[tuple[int, str], list[Scored]] = {}
    for key, outs in outputs.items():
        rows = []
        for o in outs:
            item = by_id[o.item_id]
            text = stage1(o)
            reformatted = reformatter.apply(text, item)
            loss = o.status in LOSSES
            off = scoring.score(text, item)
            on = scoring.score(reformatted, item)
            rows.append(Scored(o.item_id, o.arm, o.run, text, reformatted,
                               off.correct and not loss, on.correct and not loss, off.readable))
        scored[key] = rows
    return scored


def _rate(xs: list[bool]) -> Fraction:
    return Fraction(sum(xs), len(xs)) if xs else Fraction(0)


def kept_runs(scored: dict[tuple[int, str], list[Scored]]) -> list[int]:
    """Run indices kept: the first is discarded as warm-up when there is more than one (M9)."""
    runs = sorted({r for r, _ in scored})
    return runs[1:] if len(runs) > 1 else runs


def table(scored: dict[tuple[int, str], list[Scored]], subset: list[str] | None = None) -> dict:
    """The per-arm half of the primary results table (section 9.1) and the symmetry gate.

    Rates are pooled over the kept runs. `subset`, when given, restricts to those item ids (the
    gold-executable subset, X3).
    """
    keep = set(subset) if subset is not None else None
    runs = kept_runs(scored)
    arms = {}
    for arm in hn.ARMS:
        rows = [s for r in runs for s in scored[(r, arm)] if keep is None or s.item_id in keep]
        off = _rate([s.correct_off for s in rows])
        on = _rate([s.correct_on for s in rows])
        arms[arm] = {"n_items": len({s.item_id for s in rows}), "runs": len(runs),
                     "accuracy_off": off, "accuracy_on": on, "reformat_delta": on - off,
                     "format_compliance": _rate([s.compliant for s in rows])}
    deltas = [a["reformat_delta"] for a in arms.values()]
    spread = max(deltas) - min(deltas)
    exceeded = spread > SYMMETRY_MARGIN
    return {
        "arms": arms,
        "delta_spread": spread,
        "symmetry_margin": SYMMETRY_MARGIN,
        "symmetry_gate_exceeded": exceeded,
        "primary_condition": "reformat-off" if exceeded else "reformat-on",
        "finding": (f"reformat deltas differ across arms by {float(spread) * 100:.2f} pp, more "
                    f"than the pre-registered {float(SYMMETRY_MARGIN) * 100:.0f} pp; the primary "
                    f"comparison is reported reformat-off (O9)") if exceeded else "",
    }


def correct_by_arm(scored: dict[tuple[int, str], list[Scored]], run: int, condition: str) -> dict:
    """arm -> item id -> correct, for one run index and condition, for `harness.compare` (M10)."""
    attr = "correct_on" if condition == "reformat-on" else "correct_off"
    return {arm: {s.item_id: getattr(s, attr) for s in scored[(run, arm)]} for arm in hn.ARMS}


def measurements(scored: dict[tuple[int, str], list[Scored]], snapshot: it.Snapshot,
                 config: hn.Config, workload: str) -> list[result.Measurement]:
    """Rows for `benchmarks/lib/result.py`: per arm and condition, accuracy over every run kept.

    Each is a model's output, so it is summarised over the runs with the warm-up discarded and
    a BCa interval (VM1.3). The framing caveat travels with every row (P5).
    """
    runs = sorted({r for r, _ in scored})
    rows = []
    for arm in hn.ARMS:
        for metric, attr in (("accuracy_reformat_off", "correct_off"),
                             ("accuracy_reformat_on", "correct_on"),
                             ("format_compliance", "compliant")):
            per_run = [float(_rate([getattr(s, attr) for s in scored[(r, arm)]])) for r in runs]
            rows.append(result.summarise(
                per_run, metric=metric, units="ratio", workload=workload,
                n=len(snapshot.items), arm=arm, model=config.model.model,
                model_version=config.model.model_version, seed=config.model.seed,
                notes=f"items_snapshot={snapshot.digest} stage2={config.stage2_digest}",
                caveat=FRAMING))
    return rows
