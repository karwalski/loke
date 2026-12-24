# MK8 — story evidence

Full text of the Done rows of epic MK8, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## MK8.7

Status: **Done**

<!-- begin MK8.7 -->
**Cross-dataset relationships** — Define foreign key relationships: server_id links hardware↔metrics↔incidents↔changes↔assets. app_id links performance↔servers (via deployment mapping). Add relationship metadata to dataset registry so moke can suggest joins and cross-dataset queries.

**Status detail:** **Done** — it was not, until MK20.5. The registry and its suggestions were defined in `index.tkt` and called from nowhere, and the `relationships` structure rendered on no page; a function the calling page cannot reach is not a shipped feature. Now in `static/js/moke-relationships.js`, rendered on `/chat`, with every declared join verified against the real columns
<!-- end MK8.7 -->
