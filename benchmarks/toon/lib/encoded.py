"""The F4 TOON rows: encodings made OUTSIDE this harness, by toke (story VM1.7).

Why the encodings come from elsewhere
-------------------------------------
`serialisers.py` explains why this harness will not write its own TOON encoder: one
written from the format's description would measure a format of the harness's own
invention under TOON's name. So the TOON text is produced by code that already ships
and is already tested, built with the pinned compiler:

    f4_toon_loke  core.optimiser.toon.jsontotoon — loke's codec (MK6.7)
    f4_toon_std   std.toon toon.fromjson — toke's standard library, same pin

`benchmarks/toon/encode.sh` builds `driver/toonenc.tk` and runs it over the payloads
`run.py --write-payloads` writes. This module only reads what it produced.

Neither is the toon-format/toon reference implementation the methodology names, and
every row says so. A figure from them is a figure about loke's encoder (and toke's),
which is the encoder loke would actually send, so it is the one worth having; it is not
a figure about TOON as specified upstream.

Three guards stand between an encoding and a token count
--------------------------------------------------------
1. **Refusal is not a count.** loke's codec refuses shapes it cannot carry (nested
   objects, exponents, some escapes) and writes an empty file. That pairing is
   reported as refused, with the codec's reason, never counted as zero tokens.
2. **Round trip.** The encoder's own decoder must give back the payload run.py
   generated, compared as parsed JSON. A lossy encoding shows the model different
   data, so its token count is not comparable and the pairing is excluded.
3. **Pinned bytes.** Each encoding's SHA-256 is pinned in `datasets/encoded.sha256`.
   A token count describes specific bytes; if the encoder's output moves (a codec
   change, a different toolchain) the pin fails loudly rather than the figure quietly
   describing something else.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent.parent
PINS = HERE / "datasets" / "encoded.sha256"

TOOLCHAIN = "toke 3.2.0 (ea7ddf22)"

ENCODERS = ("f4_toon_loke", "f4_toon_std")

# The file stem the driver writes for each row.
STEM = {"f4_toon_loke": "loke", "f4_toon_std": "std"}

LABELS = {
    "f4_toon_loke": f"TOON via loke's codec (core.optimiser.toon) at {TOOLCHAIN} — not the reference implementation",
    "f4_toon_std": f"TOON via std.toon at {TOOLCHAIN} — not the reference implementation",
}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_pins(path: pathlib.Path = PINS) -> dict[str, str]:
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text().splitlines():
        if line.strip():
            d, _, name = line.partition("  ")
            out[name.strip()] = d.strip()
    return out


def write_pins(pins: dict[str, str], path: pathlib.Path = PINS) -> None:
    path.write_text("".join(f"{d}  {n}\n" for n, d in sorted(pins.items())))


class Outcome:
    """What one (payload, encoder) pairing came to. `text` is set only when usable."""

    def __init__(self, enc: str, payload: str):
        self.enc = enc
        self.payload = payload
        self.text: str | None = None
        self.digest: str | None = None
        self.problem: str | None = None

    @property
    def usable(self) -> bool:
        return self.text is not None and self.problem is None


def load(encdir: pathlib.Path, enc: str, payload_name: str, payload: Any,
         pins: dict[str, str]) -> Outcome:
    """Read one encoding and apply the three guards. Never raises on bad input."""
    o = Outcome(enc, payload_name)
    stem = encdir / f"{payload_name}.{STEM[enc]}"
    toon_path = pathlib.Path(f"{stem}.toon")
    back_path = pathlib.Path(f"{stem}.back.json")
    if not toon_path.exists():
        o.problem = f"no encoding at {toon_path.name}; run benchmarks/toon/encode.sh"
        return o
    text = toon_path.read_text(encoding="utf-8")
    if text == "":
        why_path = pathlib.Path(f"{stem}.why")
        why = why_path.read_text(encoding="utf-8").strip() if why_path.exists() else ""
        o.problem = "refused by the encoder" + (f": {why}" if why else "")
        return o
    try:
        back = json.loads(back_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        o.problem = "its decoder did not give back JSON, so the round trip is unproven. Excluded."
        return o
    if back != payload:
        o.problem = ("does not round-trip: the encoder's decoder gives back different data, "
                     "so its token count describes something else. Excluded.")
        return o
    o.digest = sha(text)
    key = toon_path.name
    if key in pins and pins[key] != o.digest:
        o.problem = (f"encoding changed (pinned {pins[key][:12]}, now {o.digest[:12]}). "
                     "The encoder's output moved; re-pin deliberately or find out why.")
        return o
    o.text = text
    return o
