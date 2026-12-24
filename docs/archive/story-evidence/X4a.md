# X4a — story evidence

Full text of the Done rows of epic X4a, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## X4a.1

Status: **Done**

<!-- begin X4a.1 -->
**toke: multi-file module resolution** — Add a `--module-path <dir>` flag (repeatable) to toke that tells the compiler where to search for imported modules. When compiling `source.tk` that contains `i=alias:module.path;`, the compiler searches each `--module-path` directory for a file whose `m=` declaration matches `module.path`. Resolves the module's type interface (generates `.tki` if needed) so the importing file can type-check. At link time, compiles all transitively imported modules and links them together. This is the critical missing piece — without it, no multi-file toke program can compile.
<!-- end X4a.1 -->

## X4a.3

Status: **Done**

<!-- begin X4a.3 -->
**Verify loke API handlers compile and execute** — Once X4a.1 and X4a.2 are complete, verify that all loke API handlers compile with module resolution and return correct responses: `/api/health` (returns loke version, Ollama status, port), `/api/pipeline` (runs privacy pipeline on input text, returns anonymised output), `/api/models` (returns available model list from Ollama), `/api/settings` (returns current config). Test from moke's chat interface — a prompt should flow through the full pipeline and return an LLM response. **Re-verified 2026-09-24 (RV1.2): this was FALSE until today, and it is true now.** The handlers compiled, but with the server running, `/api/health`, `/api/models` and `/api/pipeline` each killed the worker process on their first request. The pages `/privacy`, `/savings` and `/pipeline` did the same. The cause was F10.36: ooke objects compiled by an older toke clobbered the runtime's thread-local error flag. Fixed there. Evidence now: `scripts/smoke_serve.sh` makes a real request to every route and fails on a dropped connection. It is in `quality-gate.sh`'s test step, and it went red against the old objects before it was trusted.
<!-- end X4a.3 -->

## X4a.4

Status: **Done** — 2026-09-25

<!-- begin X4a.4 -->
**Verify moke API handlers compile and execute** — Verify moke's API handlers: `/api/health` (proxies to loke health), `/api/feedback` (stores feedback), `/api/memory` (searches memory palace), `/api/datasets` (lists uploaded datasets), `/api/upload` (processes CSV upload), `/api/pipeline` (proxies pipeline call through loke). **Reopened 2026-09-24 (RV1.2).** The moke tree has 0 compile errors, but six objects still fail IR assembly (MK21.16), so there is no moke binary. A handler cannot "execute and return correct responses" from a server that cannot be built. This row is also the cited evidence for retiring BUG-7, so that retirement no longer has evidence either. The BUG-7 line in the BG1 migration table is annotated to match. **Done 2026-09-25, re-verified against the running server.** moke links (MK21.16). `scripts/smoke_serve_moke.sh` requests 11 pages and loads all 17 datasets through `/api/datasets`, and it is in the gate. Running it the first time fixed `/` and `/chat`, which returned null (LS1.1u). 

**2026-10-08 (LS1.4a).** The description "`/api/feedback` (stores feedback)" was not true until now: the handler answered 200 with a clock-generated id and stored nothing (the smoke judged only the echoed rating). It now stores the rating in `core.feedback.store` and answers the stored id; `smoke_serve_moke.sh` reads the row back from `loke.db`.
<!-- end X4a.4 -->
