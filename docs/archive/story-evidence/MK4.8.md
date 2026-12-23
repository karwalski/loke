# MK4.8 — story evidence

Full text of the Done rows of epic MK4.8, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## MK4.8.7

Status: **Done**

<!-- begin MK4.8.7 -->
**Semantic colour coding for chart values** — Dashboard charts should colour-code data values by semantic meaning when grouping by categorical columns. Three tiers: (1) **Known-value matching** — pattern-match group labels against a built-in dictionary: negative/warning/error terms (failed, critical, expired, breach, overdue, rejected, blocked, offline, down, high-risk, P1, RESTRICTED) → red; positive/success terms (passed, healthy, active, approved, resolved, online, up, compliant, low-risk, PUBLIC) → green; neutral/missing terms (unknown, null, n/a, other, pending, none, unclassified) → grey. (2) **LLM-assisted** — when the LLM generates DDL, it can nominate `"colour": "red"/"green"/"amber"/"grey"` per data series based on the question context (e.g., "show servers with expired warranties" → expired = red, valid = green). Add `colour` as an optional field in the DDL card schema. (3) **Local pattern fallback** — for values not in the dictionary and no LLM hint, run a simple client-side classifier: numeric ranges (high = amber/red, low = green for metrics like CPU/error rate; inverted for metrics like uptime/availability), boolean (true = green, false = red), status-like strings (regex against common status patterns). Implement the colour map as a JS object in `dashboard.tkt` with the dictionary and pattern matcher. Chart.js `backgroundColor` array populated per data point.
<!-- end MK4.8.7 -->
