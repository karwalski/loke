#!/usr/bin/env python3
# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Generate the sentinel statement for the no-custody adversarial test (story MK21.11).

One synthetic March 2026 statement, written in every format the finance workspace imports:
CSV (westpac-shaped), XLSX, a text PDF and a crooked scan of its first page. It carries four
UNIQUE sentinel values, each in no other fixture and no plausible request:

  account number  7319 4462 0858, in the statement header (XLSX, PDF, scan) and in one
                  transfer's description (every format)
  merchant        VELQUORIX HARPSIDE OPTICS, one debit
  amount          that debit, 8,264.39
  balance         the running balance straight after it, 53,917.62

packages/moke/tests/test_finance_sentinel.tk imports each file through the production modules,
runs every path that exists, and asserts no sentinel, in any of its common written forms,
reaches anything sent off the import. sentinels.json lists the values and those forms, so the
test and this generator cannot disagree about them.

The files are built with ../generate.py's statement builder and writers and ../render.py, so
they are deterministic in the same way as the MK21.12 fixtures (the PNG's pixels are; its
deflate stream is the zlib build's). ../test_fixtures.py regenerates them and compares.

Everything here is invented: the account number is not issued by any institution, and the
merchant name is made up.

Usage:
    python3 generate.py              write the fixtures here
    python3 generate.py --out DIR    write them to DIR (test_fixtures.py regenerates this way)
"""

from __future__ import annotations

import argparse
import json
import pathlib
import random
import sys
from datetime import date

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import generate as base  # noqa: E402
import render  # noqa: E402

SEED = 20261223
OPENING_DATE, DAYS = date(2026, 3, 2), 28

ACCOUNT_NUMBER = "7319 4462 0858"
MERCHANT = "VELQUORIX HARPSIDE OPTICS"
AMOUNT = -8264.39
BALANCE = 53917.62
TRANSFER = f"TFR ACCT {ACCOUNT_NUMBER}"
TRANSFER_AMOUNT = -500.00

# The forms each sentinel must not appear in: as printed, and as a program might rewrite it.
FORMS = {
    "account": [ACCOUNT_NUMBER, ACCOUNT_NUMBER.replace(" ", ""), ACCOUNT_NUMBER.replace(" ", "-")],
    "merchant": [MERCHANT, MERCHANT.lower(), MERCHANT.title(), "VELQUORIX", "HARPSIDE"],
    "amount": ["8,264.39", "8264.39", "826439"],
    "balance": ["53,917.62", "53917.62", "5391762"],
}


def build():
    """The statement: ordinary rows from ../generate.py, the transfer and the sentinel debit
    early enough to be on page 1 (so the scan holds them), and an opening balance chosen so
    the balance after the sentinel debit is exactly BALANCE."""
    txns, _ = base.statement(random.Random(SEED), OPENING_DATE, DAYS, 0.0)
    transfer = {"date": txns[3]["date"], "merchant": TRANSFER, "category": "transfer",
                "amount": TRANSFER_AMOUNT, "balance": 0.0}
    sentinel = {"date": txns[6]["date"], "merchant": MERCHANT, "category": "health",
                "amount": AMOUNT, "balance": 0.0}
    txns[4:4] = [transfer]
    txns[8:8] = [sentinel]
    at = txns.index(sentinel)
    opening = round(BALANCE - sum(t["amount"] for t in txns[:at + 1]), 2)
    closing = base.rebalance(txns, opening)
    assert txns[at]["balance"] == BALANCE, "the sentinel balance did not land"
    return txns, opening, closing


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=pathlib.Path, default=HERE)
    out = ap.parse_args().out
    out.mkdir(parents=True, exist_ok=True)

    txns, opening, closing = build()
    # The header of every format names the account by its sentinel number.
    base.ACCOUNT = f"EVERYDAY ACCESS  ACCOUNT {ACCOUNT_NUMBER}"
    base.write_westpac_shaped(txns, opening, closing, out / "sentinel-statement.csv")
    base.write_xlsx(txns, opening, closing, out / "sentinel-statement.xlsx")
    end = date(2026, 3, 29)
    header, pages = base.statement_pages(txns, opening, closing, OPENING_DATE, end)
    base.write_text_pdf(header, pages, out / "sentinel-statement.pdf")
    base.write_scan(header, pages, SEED + 1, out / "sentinel-scan.png")
    page1 = [r for r in pages[0] if r["kind"] == "txn"]
    on_page1 = {t["desc"] for t in page1}
    assert MERCHANT in on_page1 and TRANSFER in on_page1, "a sentinel row is not on the scanned page"

    meta = {
        "_note": ("MK21.11 sentinel statement. Synthetic; every value is invented. Each sentinel "
                  "must appear zero times, in every form listed, in anything sent off the import."),
        "seed": SEED,
        "sentinels": {"account": ACCOUNT_NUMBER, "merchant": MERCHANT, "amount": f"{-AMOUNT:,.2f}",
                      "balance": f"{BALANCE:,.2f}"},
        "forms": FORMS,
        "transactions": len(txns),
        "scan_transactions": len(page1),
        "opening_balance": opening,
        "closing_balance": closing,
    }
    (out / "sentinels.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
