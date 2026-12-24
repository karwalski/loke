# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Run the three CB1 arms over an item set (story CB1.2).

`docs/specifications/correctness-benchmark.md` sections 2, 3, 5 and 7. One generation model
serves every arm (2.2, Z3): the harness holds one `model` callable and one model configuration,
so a per-arm model or decoding difference cannot be expressed. What differs between arms is the
prompt's data block, chosen by template:

  A  the question and the table's CSV text, unmodified and untruncated (E1)
  B  the question and the schema profile, no rows (E2)
  C  as B, and the reply is an artifact the injected `executor` validates and runs (E3, E4)

The profile and the executor are parameters. In a real run they are loke's NC1.2 profile emitter
and its production artifact executor (E4: never a benchmark-only path); in the tests they are
fakes. The harness never executes an artifact itself, and has no Python path for one (S1, S2).

Scoring rules this module enforces:
  - the denominator is every item for every arm (K1). An arm A context failure (E1, K6), an
    artifact rejected after the re-ask budget (K3), an inexpressible item (K2) and a model error
    after the budget are outputs scored incorrect, never skips
  - the retry budget is one number for all arms (section 3): a model error consumes it in any
    arm, and an artifact rejection consumes the same budget in arm C
  - every arm B and C dispatch, re-asks included, is checked for a sentinel value that occurs
    exactly once in the item's table; if it is in the outbound payload the run is void (E2, Z1)
  - void conditions abort, they are not adjusted (7.6): Z1 sentinel, Z4 item set, Z5 gold
    executability over 10%, Z6 pre-registration digest mismatch
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

from benchmarks.cb1 import gold as gd
from benchmarks.cb1 import items as it
from benchmarks.cb1 import stats

ARMS = ("A", "B", "C")
PRIMARY = ("A", "C")
SECONDARY = (("A", "B"), ("B", "C"))


class VoidRun(RuntimeError):
    """A void condition of spec section 7.6 held. The run is void, not adjusted."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"run void ({code}): {detail}")
        self.code = code
        self.detail = detail


class ContextOverflow(RuntimeError):
    """The prompt does not fit the model's context window (E1)."""


class ModelError(RuntimeError):
    """The provider failed to answer. Consumes the retry budget."""


@dataclass(frozen=True)
class ModelReply:
    text: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    # DA1.1 section 5.3: provider_reported, local_tokeniser or heuristic. Anything but
    # provider_reported is an estimate and is labelled one.
    tokens_source: str = "heuristic"


@dataclass(frozen=True)
class ExecResult:
    """What the production executor did with an artifact.

    status: "ok" (values computed locally), "rejected" (failed contract validation, may be
    re-asked), or "inexpressible" (the operation set cannot express the item, K2).
    values: (label, value) pairs of the locally computed result.
    """

    status: str
    values: tuple[tuple[str, str], ...] = ()
    reason: str = ""


@dataclass(frozen=True)
class Dispatch:
    kind: str                 # "initial", "retry" (model error), "reask" (artifact rejected),
                              # "result_return" (a local result sent back to the model, A3)
    bytes_out: int
    tokens_in: int | None
    tokens_out: int | None
    tokens_source: str


@dataclass
class ArmOutput:
    item_id: str
    arm: str
    run: int
    status: str               # answered | executed | context_failure | rejected | inexpressible | model_error
    text: str = ""            # A and B: the model's prose; C: the last artifact
    result: ExecResult | None = None
    reason: str = ""
    dispatches: list[Dispatch] = field(default_factory=list)

    @property
    def reasks(self) -> int:
        return sum(1 for d in self.dispatches if d.kind == "reask")


@dataclass(frozen=True)
class Prompts:
    """One template per arm, differing only in the data block and output kind (section 3).

    Placeholders: {question} {constraints} {format}, and {data} in A or {profile} in B and C.
    `reask` is sent after a rejected artifact, with {reason} and {artifact}.
    """

    a: str
    b: str
    c: str
    reask: str

    def __post_init__(self) -> None:
        if "{data}" not in self.a or "{profile}" in self.a:
            raise ValueError("arm A's template carries {data} and no {profile}")
        for arm, t in (("B", self.b), ("C", self.c)):
            if "{profile}" not in t or "{data}" in t:
                raise ValueError(f"arm {arm}'s template carries {{profile}} and no {{data}} (E2)")

    def of(self, arm: str) -> str:
        return {"A": self.a, "B": self.b, "C": self.c}[arm]


@dataclass(frozen=True)
class ModelConfig:
    model: str
    model_version: str
    decoding: tuple[tuple[str, object], ...]   # temperature, top_p, max_tokens, stop, ...
    seed: int | None = None


@dataclass(frozen=True)
class Config:
    model: ModelConfig
    prompts: Prompts
    retry_budget: int
    runs: int
    stage2_digest: str = ""    # the frozen reformat step's digest (CB1.2a), when there is one

    def preregistration(self, snapshot: it.Snapshot) -> dict:
        """Everything F1 freezes that this harness can see, as one record."""
        return {
            "arms": list(ARMS), "primary": f"{PRIMARY[0]} vs {PRIMARY[1]}",
            "model": self.model.model, "model_version": self.model.model_version,
            "decoding": [list(p) for p in self.model.decoding], "seed": self.model.seed,
            "prompts": {"A": self.prompts.a, "B": self.prompts.b, "C": self.prompts.c,
                        "reask": self.prompts.reask},
            "retry_budget": self.retry_budget, "runs": self.runs,
            "stage2_digest": self.stage2_digest, "items_snapshot": snapshot.digest,
        }

    def digest(self, snapshot: it.Snapshot) -> str:
        blob = json.dumps(self.preregistration(snapshot), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def sentinel(table_text: str) -> str | None:
    """A cell value that occurs exactly once in the table's rows and is not a header.

    The longest such value, ties broken by order, of at least three characters, so that a hit
    in the payload is not a coincidence of a short number. None when the table has none.
    """
    header, rows = it.table_rows(table_text)
    counts = Counter(cell.strip() for row in rows for cell in row)
    names = {h.strip() for h in header}
    best = None
    for row in rows:
        for cell in row:
            v = cell.strip()
            if len(v) >= 3 and counts[v] == 1 and v not in names:
                if best is None or len(v) > len(best):
                    best = v
    return best


Model = Callable[[str], ModelReply]
Profile = Callable[[it.Item, str], str]
Executor = Callable[[str, it.Item], ExecResult]


class Harness:
    def __init__(self, snapshot: it.Snapshot, config: Config, model: Model,
                 profile: Profile, executor: Executor):
        self.snapshot = snapshot
        self.config = config
        self.model = model
        self.profile = profile
        self.executor = executor

    def _send(self, out: ArmOutput, prompt: str, kind: str, guard: str | None) -> ModelReply:
        if guard is not None and guard in prompt:
            raise VoidRun("Z1", f"arm {out.arm} item {out.item_id}: a value unique to the "
                                f"table is in the outbound payload; the arm is not schema-only")
        reply = self.model(prompt)
        out.dispatches.append(Dispatch(kind, len(prompt.encode("utf-8")), reply.tokens_in,
                                       reply.tokens_out, reply.tokens_source))
        return reply

    def run_item(self, item: it.Item, arm: str, run: int) -> ArmOutput:
        table = self.snapshot.table_text(item)
        out = ArmOutput(item.item_id, arm, run, status="model_error")
        fields = {"question": item.question, "constraints": item.constraints,
                  "format": item.answer_format}
        if arm == "A":
            fields["data"] = table
            guard = None
        else:
            fields["profile"] = self.profile(item, table)
            guard = sentinel(table)
        prompt = self.config.prompts.of(arm).format(**fields)
        budget = self.config.retry_budget
        kind = "initial"
        while True:
            try:
                reply = self._send(out, prompt, kind, guard)
            except ContextOverflow:
                out.status, out.reason = "context_failure", "prompt exceeds the context window (E1)"
                return out
            except ModelError as e:
                if budget == 0:
                    out.status, out.reason = "model_error", f"model error after the retry budget: {e}"
                    return out
                budget -= 1
                kind = "retry"
                continue
            out.text = reply.text
            if arm != "C":
                out.status = "answered"
                return out
            res = self.executor(reply.text, item)
            out.result = res
            if res.status == "ok":
                out.status = "executed"
                return out
            if res.status == "inexpressible":
                out.status, out.reason = "inexpressible", res.reason
                return out
            if budget == 0:
                out.status, out.reason = "rejected", f"rejected after the re-ask budget: {res.reason}"
                return out
            budget -= 1
            kind = "reask"
            prompt = self.config.prompts.reask.format(reason=res.reason, artifact=reply.text)

    def run(self, preregistered: str, gold_report: gd.GoldReport) -> dict[tuple[int, str], list[ArmOutput]]:
        """Every run index, every arm, every item, in the snapshot's order.

        `preregistered` is the digest recorded before the first scoring run (F2). The gold
        report must cover exactly this item set and must not be void.
        """
        actual = self.config.digest(self.snapshot)
        if preregistered != actual:
            raise VoidRun("Z6", f"pre-registration digest {preregistered[:12]} does not match "
                                f"the configuration run, {actual[:12]}")
        ids = [i.item_id for i in self.snapshot.items]
        if [o.item_id for o in gold_report.outcomes] != ids:
            raise VoidRun("Z4", "the gold report is not over this item set")
        if gold_report.void:
            raise VoidRun("Z5", f"{len(gold_report.excluded)} of {len(ids)} items are not "
                                f"gold-executable, more than {gd.EXCLUDED_LIMIT:.0%}")
        if it.verify(self.snapshot):
            raise VoidRun("Z4", "table bytes changed since the snapshot")
        outputs: dict[tuple[int, str], list[ArmOutput]] = {}
        for run in range(self.config.runs):
            for item in self.snapshot.items:
                for arm in ARMS:
                    outputs.setdefault((run, arm), []).append(self.run_item(item, arm, run))
        return outputs


def compare(correct: dict[str, dict[str, bool]], subset: list[str] | None = None,
            alpha: float = 0.05) -> list[dict]:
    """The paired comparisons table (section 9.2) for one run index and one condition.

    `correct` maps arm to item id to correctness. The primary comparison (M6) is tested at
    `alpha` as is; the secondary ones carry Benjamini-Hochberg adjusted p-values (M7).
    """
    if subset is not None:
        keep = set(subset)
        correct = {arm: {k: v for k, v in m.items() if k in keep} for arm, m in correct.items()}
    rows = [stats.paired(PRIMARY[0], correct[PRIMARY[0]], PRIMARY[1], correct[PRIMARY[1]], alpha).record()]
    rows[0]["role"] = "primary"
    secondary = [stats.paired(x, correct[x], y, correct[y], alpha).record() for x, y in SECONDARY]
    for row, adj in zip(secondary, stats.benjamini_hochberg([r["mcnemar_p"] for r in secondary])):
        row["role"] = "secondary"
        row["bh_adjusted_p"] = adj
    return rows + secondary


DESCRIPTIVE_BELOW = 15     # M8: a breakdown cell under 15 items is descriptive only, untested


def _cell(v: list[int]) -> dict:
    return {"expressible": v[0], "n": v[1], "descriptive_only": v[1] < DESCRIPTIVE_BELOW}


def coverage(snapshot: it.Snapshot, outputs: list[ArmOutput]) -> dict:
    """Arm C coverage (K4, K5): what it could express, by concept and domain, with reasons.

    Only "inexpressible" counts against coverage. An artifact rejected after the re-ask budget
    is scored incorrect (K3) but was expressible in the operation set, so it is not counted
    here; that reading is this harness's and is listed as open in CB1.2's row.
    """
    by_id = {i.item_id: i for i in snapshot.items}
    total = len(outputs)
    expressed = [o for o in outputs if o.status not in ("inexpressible",)]
    cells: dict[str, dict[str, list[int]]] = {"concept": {}, "domain": {}}
    for o in outputs:
        item = by_id[o.item_id]
        ok = o.status != "inexpressible"
        for c in item.concepts or ("unrecorded",):
            cells["concept"].setdefault(c, [0, 0])
            cells["concept"][c][0] += ok
            cells["concept"][c][1] += 1
        d = item.domain or "unrecorded"
        cells["domain"].setdefault(d, [0, 0])
        cells["domain"][d][0] += ok
        cells["domain"][d][1] += 1
    return {
        "items": total,
        "expressible": len(expressed),
        "proportion": len(expressed) / total if total else 0.0,
        "by_concept": {k: _cell(v) for k, v in sorted(cells["concept"].items())},
        "by_domain": {k: _cell(v) for k, v in sorted(cells["domain"].items())},
        "inexpressible": [{"item_id": o.item_id, "reason": o.reason}
                          for o in outputs if o.status == "inexpressible"],
    }
