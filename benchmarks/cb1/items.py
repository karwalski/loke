# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Item loading and snapshotting for the CB1 correctness benchmark (story CB1.2).

`docs/specifications/correctness-benchmark.md` section 4.1: the primary benchmark is
InfiAgent-DABench (arXiv:2401.05507, Apache-2.0), 257 closed-form questions over 52 CSV files.
This module reads items in DABench's published layout, a questions JSON Lines file, a labels
JSON Lines file and a directory of tables, and pins exactly what was read: every file is hashed
with SHA-256 and the snapshot digest is taken over the sorted (path, hash) pairs, so a run can
name the bytes it scored against and a changed file changes the digest (F1, Z4).

A snapshot cannot be made without a licence record. The record travels with every result.

Nothing is downloaded here. The tests read a few synthetic items under `fixtures/`, written for
this harness: they are not DABench items and no figure may be computed from them.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import pathlib
from dataclasses import dataclass, field


class ItemError(ValueError):
    """An item set that cannot be loaded as given."""


@dataclass(frozen=True)
class Licence:
    """Where a dataset came from and on what terms. Every field is required."""

    dataset: str
    licence: str
    source: str

    def __post_init__(self) -> None:
        for name in ("dataset", "licence", "source"):
            if not getattr(self, name).strip():
                raise ItemError(f"licence record lacks {name}")


@dataclass(frozen=True)
class Item:
    """One closed-form question and its gold answer.

    `answers` holds DABench's `common_answers`: (answer name, value) pairs. An item is correct
    only when every one of them is (DABench's strict rule, section 4.1).
    """

    item_id: str
    question: str
    constraints: str
    answer_format: str
    file_name: str
    answers: tuple[tuple[str, str], ...]
    concepts: tuple[str, ...] = ()
    level: str = ""
    domain: str = ""


@dataclass
class Snapshot:
    """An item set as read, with the hash of every byte it came from."""

    items: list[Item]
    tables_dir: pathlib.Path
    licence: Licence
    file_hashes: dict[str, str] = field(default_factory=dict)

    @property
    def digest(self) -> str:
        h = hashlib.sha256()
        for rel in sorted(self.file_hashes):
            h.update(f"{rel}\0{self.file_hashes[rel]}\n".encode("utf-8"))
        return h.hexdigest()

    def table_path(self, item: Item) -> pathlib.Path:
        return self.tables_dir / item.file_name

    def table_text(self, item: Item) -> str:
        return self.table_path(item).read_text(encoding="utf-8")

    def record(self) -> dict:
        """What a results file carries about the item set."""
        return {
            "snapshot_sha256": self.digest,
            "items": len(self.items),
            "files": dict(sorted(self.file_hashes.items())),
            "dataset": self.licence.dataset,
            "licence": self.licence.licence,
            "source": self.licence.source,
        }


def sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_jsonl(path: pathlib.Path) -> list[dict]:
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise ItemError(f"{path.name}:{n}: not JSON ({e.msg})") from None
    return rows


def load(questions: pathlib.Path, labels: pathlib.Path, tables_dir: pathlib.Path,
         licence: Licence) -> Snapshot:
    """Read items in DABench's layout and hash every file they depend on.

    Refuses, rather than skips: a question without a label, a label without a question, a
    duplicate id, an empty answer list, or a table that is not there. Dropping an item here
    would change the denominator before any arm ran (section 5, K1).
    """
    qrows = _read_jsonl(questions)
    lrows = _read_jsonl(labels)
    labelled: dict[str, list] = {}
    for row in lrows:
        key = str(row.get("id"))
        if key in labelled:
            raise ItemError(f"label {key} appears twice")
        labelled[key] = row.get("common_answers") or []

    items: list[Item] = []
    seen: set[str] = set()
    hashes = {questions.name: sha256_file(questions), labels.name: sha256_file(labels)}
    for row in qrows:
        key = str(row.get("id"))
        if key in seen:
            raise ItemError(f"question {key} appears twice")
        seen.add(key)
        if key not in labelled:
            raise ItemError(f"question {key} has no label")
        pairs = labelled[key]
        if not pairs:
            raise ItemError(f"question {key} has an empty answer list")
        answers = tuple((str(name), str(value)) for name, value in pairs)
        table = tables_dir / str(row.get("file_name", ""))
        if not row.get("file_name") or not table.is_file():
            raise ItemError(f"question {key}: table {row.get('file_name')!r} is missing")
        hashes[f"tables/{table.name}"] = sha256_file(table)
        items.append(Item(
            item_id=key,
            question=str(row.get("question", "")),
            constraints=str(row.get("constraints", "")),
            answer_format=str(row.get("format", "")),
            file_name=table.name,
            answers=answers,
            concepts=tuple(row.get("concepts") or ()),
            level=str(row.get("level", "")),
            domain=str(row.get("domain", "")),
        ))
    orphans = sorted(set(labelled) - seen)
    if orphans:
        raise ItemError(f"labels without a question: {orphans}")
    return Snapshot(items=items, tables_dir=tables_dir, licence=licence, file_hashes=hashes)


def verify(snapshot: Snapshot) -> list[str]:
    """Files whose bytes no longer match the snapshot. Empty when nothing changed."""
    changed = []
    for rel, want in sorted(snapshot.file_hashes.items()):
        if rel.startswith("tables/"):
            path = snapshot.tables_dir / rel[len("tables/"):]
            if not path.is_file() or sha256_file(path) != want:
                changed.append(rel)
    return changed


def table_rows(text: str) -> tuple[list[str], list[list[str]]]:
    """Header and data rows of a CSV table."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or not any(h.strip() for h in rows[0]):
        raise ItemError("table has no header")
    return rows[0], rows[1:]
