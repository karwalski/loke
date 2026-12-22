# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""The gold-executability invariant, asserted before any arm runs (story CB1.2, spec 4.6).

X1: for every item, the harness asserts the gold answer is reproducible in the harness
environment. X2: an item where it is not goes to a harness-excluded set, with its reason, and is
never dropped silently. X4 / Z5: if that set is more than 10% of the items, the run is void.

Per item, in order, the first failure is the reason:

  1. the table's bytes still match the snapshot
  2. the table parses as CSV with a header
  3. the gold answers, written in the template, score correct through `scoring.score`, so the
     scorer can read what it is meant to accept
  4. where a gold program is supplied for the item (`<programs_dir>/<item_id>.py`), it runs in
     the harness sandbox and what it prints scores correct

An item with no gold program passes on 1 to 3 and is reported with basis "label-only", so a
reader can see how many items were reproduced by execution and how many were only read.

The sandbox (section 4.4, S1 and S4) is the harness's, not loke's: a child Python in isolated
mode (`-I`), in a throwaway directory holding a copy of the one table, with an empty environment
apart from PATH, a CPU-time limit and a wall-clock timeout. It does not cut the network; that is
stated here as a property of the harness and is no loke security claim. It only ever runs the
benchmark's own gold programs. A model-returned artifact is never executed here (S1, S2).
"""

from __future__ import annotations

import csv
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
import pathlib

from benchmarks.cb1 import items as it
from benchmarks.cb1 import scoring

EXCLUDED_LIMIT = 0.10          # X4: more than this share excluded voids the run
CPU_SECONDS = 30
WALL_SECONDS = 60


@dataclass(frozen=True)
class GoldOutcome:
    item_id: str
    executable: bool
    basis: str                 # "program", "label-only", or "" when excluded
    reason: str = ""


@dataclass
class GoldReport:
    outcomes: list[GoldOutcome] = field(default_factory=list)

    @property
    def excluded(self) -> list[GoldOutcome]:
        return [o for o in self.outcomes if not o.executable]

    @property
    def executable_ids(self) -> list[str]:
        return [o.item_id for o in self.outcomes if o.executable]

    @property
    def excluded_fraction(self) -> float:
        return len(self.excluded) / len(self.outcomes) if self.outcomes else 0.0

    @property
    def void(self) -> bool:
        return self.excluded_fraction > EXCLUDED_LIMIT

    def record(self) -> dict:
        return {
            "items": len(self.outcomes),
            "executable": len(self.executable_ids),
            "by_program": sum(1 for o in self.outcomes if o.basis == "program"),
            "label_only": sum(1 for o in self.outcomes if o.basis == "label-only"),
            "excluded": [{"item_id": o.item_id, "reason": o.reason} for o in self.excluded],
            "excluded_fraction": self.excluded_fraction,
            "void": self.void,
        }


def _limit_cpu() -> None:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))


def run_sandboxed(program: pathlib.Path, table: pathlib.Path) -> tuple[int, str]:
    """Run one gold program in the harness sandbox. Returns (exit code, stdout)."""
    with tempfile.TemporaryDirectory(prefix="cb1-gold-") as work:
        workdir = pathlib.Path(work)
        shutil.copy(table, workdir / table.name)
        shutil.copy(program, workdir / "gold.py")
        try:
            done = subprocess.run(
                [sys.executable, "-I", "gold.py"],
                cwd=workdir, env={"PATH": "/usr/bin:/bin", "HOME": str(workdir)},
                capture_output=True, text=True, timeout=WALL_SECONDS,
                preexec_fn=_limit_cpu, stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return -1, ""
        return done.returncode, done.stdout


def check_item(snapshot: it.Snapshot, item: it.Item,
               programs_dir: pathlib.Path | None) -> GoldOutcome:
    rel = f"tables/{item.file_name}"
    table = snapshot.table_path(item)
    if not table.is_file() or it.sha256_file(table) != snapshot.file_hashes.get(rel):
        return GoldOutcome(item.item_id, False, "", "table bytes differ from the snapshot")
    try:
        header, _ = it.table_rows(table.read_text(encoding="utf-8"))
    except (it.ItemError, UnicodeDecodeError, csv.Error) as e:
        return GoldOutcome(item.item_id, False, "", f"table does not parse: {e}")
    if not scoring.score(scoring.template_of(item.answers), item).correct:
        return GoldOutcome(item.item_id, False, "", "the scorer does not accept the gold answer")
    program = programs_dir / f"{item.item_id}.py" if programs_dir else None
    if program is None or not program.is_file():
        return GoldOutcome(item.item_id, True, "label-only")
    code, out = run_sandboxed(program, table)
    if code != 0:
        return GoldOutcome(item.item_id, False, "", f"gold program exited {code}")
    if not scoring.score(out, item).correct:
        return GoldOutcome(item.item_id, False, "", "gold program output does not match the label")
    return GoldOutcome(item.item_id, True, "program")


def check(snapshot: it.Snapshot, programs_dir: pathlib.Path | None = None) -> GoldReport:
    return GoldReport([check_item(snapshot, item, programs_dir) for item in snapshot.items])

