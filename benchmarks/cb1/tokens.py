# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Token and cost accounting per CB1 arm (story CB1.5, spec section 8).

  A1  tokens per COMPLETED task, with arm A as the named baseline. The numerator is every token
      the arm spent on every item, and the denominator is the items the benchmark's scoring marks
      correct, so a reduction that breaks the task raises the figure instead of lowering it.
      An arm that completed nothing has no figure (None), not zero and not infinity
  A2  the tokeniser is named, and `tokens_source` uses DA1.1 section 5.3's vocabulary
      (provider_reported, local_tokeniser, heuristic). An arm whose dispatches mix sources is
      labelled with the weakest one present, and anything but provider_reported is an estimate
  A3  every dispatch counts: the first, each retry, each artifact re-ask, and each
      `result_return` (a local result sent back to the model). Counting only the first dispatch
      would understate arm C
  A4  a cost line names the model, its version and the price date, and the price must be for
      the model the run used

A dispatch with no token count is refused rather than counted as zero. Octets sent are counted
exactly as well, reported with the tokeniser "bytes".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from benchmarks.cb1 import harness as hn
from benchmarks.lib import result

SOURCES = ("provider_reported", "local_tokeniser", "heuristic")   # strongest first


class AccountingError(ValueError):
    """Token accounting that cannot be done honestly from what was recorded."""


@dataclass(frozen=True)
class Price:
    """A published list price, per million tokens, as read on `price_date` (ISO date)."""

    model: str
    model_version: str
    input_per_mtok: float
    output_per_mtok: float
    currency: str
    price_date: str
    source: str

    def __post_init__(self) -> None:
        try:
            date.fromisoformat(self.price_date)
        except ValueError:
            raise AccountingError(f"price date {self.price_date!r} is not an ISO date (A4)") from None
        if not self.source.strip() or not self.currency.strip():
            raise AccountingError("a price needs its currency and its source (A4)")


@dataclass(frozen=True)
class ArmTokens:
    arm: str
    items: int
    completed: int
    tokens_in: int
    tokens_out: int
    bytes_out: int
    dispatches: int
    tokens_source: str
    mixed_sources: bool

    @property
    def tokens(self) -> int:
        return self.tokens_in + self.tokens_out

    @property
    def per_completed(self) -> float | None:
        return self.tokens / self.completed if self.completed else None

    @property
    def bytes_per_completed(self) -> float | None:
        return self.bytes_out / self.completed if self.completed else None

    @property
    def estimated(self) -> bool:
        return self.tokens_source != "provider_reported"


def account(outputs: list[hn.ArmOutput], correct: dict[str, bool]) -> ArmTokens:
    """One arm, one run: every dispatch of every item over the items scored correct."""
    if not outputs:
        raise AccountingError("no outputs")
    arm = outputs[0].arm
    if {o.item_id for o in outputs} != set(correct):
        raise AccountingError(f"arm {arm}: the outputs and the scores are not on the same items")
    tin = tout = nbytes = count = 0
    seen: set[str] = set()
    for o in outputs:
        if o.arm != arm:
            raise AccountingError("outputs of more than one arm")
        for d in o.dispatches:
            if d.tokens_in is None or d.tokens_out is None:
                raise AccountingError(f"arm {arm} item {o.item_id}: a {d.kind} dispatch has no "
                                      f"token count; it is not counted as zero")
            if d.tokens_source not in SOURCES:
                raise AccountingError(f"tokens_source {d.tokens_source!r} is not one of {SOURCES}")
            tin += d.tokens_in
            tout += d.tokens_out
            nbytes += d.bytes_out
            count += 1
            seen.add(d.tokens_source)
    weakest = max(seen, key=SOURCES.index) if seen else "heuristic"
    return ArmTokens(arm, len(outputs), sum(1 for v in correct.values() if v), tin, tout,
                     nbytes, count, weakest, len(seen) > 1)


def table(per_arm: dict[str, ArmTokens], tokenizer: str) -> dict:
    """Tokens per completed task per arm, and each arm's ratio to arm A (the baseline)."""
    if not tokenizer.strip():
        raise AccountingError("the tokeniser must be named (A2)")
    base = per_arm["A"].per_completed
    rows = {}
    for arm, t in per_arm.items():
        ratio = None if base is None or t.per_completed is None else t.per_completed / base
        rows[arm] = {"items": t.items, "completed": t.completed, "dispatches": t.dispatches,
                     "tokens": t.tokens, "tokens_per_completed_task": t.per_completed,
                     "ratio_to_A": ratio, "bytes_per_completed_task": t.bytes_per_completed,
                     "tokens_source": t.tokens_source, "estimate": t.estimated,
                     "mixed_sources": t.mixed_sources}
    return {"baseline": "A", "tokenizer": tokenizer, "arms": rows}


def cost_line(t: ArmTokens, price: Price, model: hn.ModelConfig) -> str:
    """Cost per completed task, naming the model, version and price date (A4)."""
    if (price.model, price.model_version) != (model.model, model.model_version):
        raise AccountingError(f"the price is for {price.model} {price.model_version}, the run "
                              f"used {model.model} {model.model_version}")
    if not t.completed:
        return (f"arm {t.arm}: no completed task, so no cost per completed task "
                f"({model.model} {model.model_version}, prices of {price.price_date})")
    cost = (t.tokens_in * price.input_per_mtok + t.tokens_out * price.output_per_mtok) / 1e6
    label = "estimated tokens" if t.estimated else "provider-reported tokens"
    return (f"arm {t.arm}: {cost / t.completed:.6f} {price.currency} per completed task "
            f"({t.completed} of {t.items}; {label}) at {model.model} {model.model_version} "
            f"list prices of {price.price_date} ({price.source})")


def measurements(per_run: list[dict[str, ArmTokens]], tokenizer: str, config: hn.Config,
                 workload: str, n: int) -> list[result.Measurement]:
    """Result-sink rows: tokens per completed task per arm, and the ratio to arm A, over runs.

    A run in which an arm completed nothing has no value for it, and the row is not written
    for that arm: a mean over the runs that happened to succeed would flatter it.
    """
    rows = []
    for arm in hn.ARMS:
        series = [r[arm] for r in per_run]
        values = [t.per_completed for t in series]
        ratios = [None if t.per_completed is None or r["A"].per_completed is None
                  else t.per_completed / r["A"].per_completed for t, r in zip(series, per_run)]
        source = max((t.tokens_source for t in series), key=SOURCES.index)
        for metric, units, vals in (("tokens_per_completed_task", "tokens", values),
                                    ("tokens_per_completed_task_ratio_to_A", "ratio", ratios)):
            if any(v is None for v in vals):
                continue
            rows.append(result.summarise(
                vals, metric=metric, units=units, workload=workload, n=n, arm=arm,
                tokenizer=tokenizer, model=config.model.model,
                model_version=config.model.model_version, seed=config.model.seed,
                notes=f"tokens_source={source}; baseline=A; every dispatch counted (A3)",
                caveat=("an estimate, not a measured count" if source != "provider_reported"
                        else None)))
    return rows
