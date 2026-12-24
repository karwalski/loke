# CB1 — story evidence

Full text of the Done rows of epic CB1, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## CB1.1

Status: **Done**

<!-- begin CB1.1 -->
**Define the three arms, and the honest framing** — (A) data in the prompt; (B) schema only, model answers directly; (C) schema only, model returns an artifact, loke executes locally. State which model does what in each arm: arm C does not use a *local* model for generation at all, only for custody, which answers the "handicapped by weak local models" objection. **Framing constraint:** the arm-C data flow is not novel — it is how every text-to-SQL benchmark already works and it ships in several commercial products (`docs/research/disclosure-measurement-findings.md` §10). This epic measures the **cost** of strict no-custody, candidly, and should be expected to lose ground on some question classes; it does not claim the architecture as an invention.
<!-- end CB1.1 -->
