# X4a.5 — story evidence

Full text of the Done rows of epic X4a.5, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## X4a.5.4

Status: **Done**

<!-- begin X4a.5.4 -->
**Add missing imports and type declarations** — Fix undeclared identifiers by adding imports or local type definitions. Missing imports: `core.mcp.discovery` (std.time), `core.memory.decay` (std.math), `core.auth.oauth` (std.crypto), `core.auth.refresh` (std.http), `core.feedback.reporter` (shared.types), `core.pipeline.history` (shared.types). Missing type declarations: `core.models.hardware` ($hwvendor), `core.models.infer` ($inferbackend), `core.models.mlx` ($mlxloaded), `core.models.queue` ($queuedrequest), `core.optimiser.budget` ($budgetperiod), `core.optimiser.toon` ($toontoken), `core.privacy.template` ($templateerr), `core.memory.schema` ($dbconn import from core.storage.db).
<!-- end X4a.5.4 -->
