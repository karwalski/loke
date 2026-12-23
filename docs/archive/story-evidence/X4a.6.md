# X4a.6 — story evidence

Full text of the Done rows of epic X4a.6, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## X4a.6.2

Status: **Done**

<!-- begin X4a.6.2 -->
**Implement `/api/health` — live Ollama check** — The health handler calls `ollama.healthcheck(client)` which should HTTP GET `http://127.0.0.1:11434/api/tags`. Return `{"ok":true,"loke":"0.2.0","ollama":"running"/"stopped","port":11430}`. Use `std.http` GET with timeout. **Re-verified 2026-09-24 (RV1.2), against the running server.** With Ollama not running, `/api/health` answered `{"ok":true,"loke":"0.3.0","ollama":"offline",...}`. That is the honest answer, and it comes from `shared.reachability` rather than a string-matched `http.get`. The online case was not exercised, because no Ollama was available.
<!-- end X4a.6.2 -->

## X4a.6.4

Status: **Done**

<!-- begin X4a.6.4 -->
**Implement `/api/pipeline` — proxy to Ollama** — Accept `{text, system_prompt, model}`, POST to `http://127.0.0.1:11434/api/generate` with model and prompt, return response. Privacy pipeline runs first (placeholder pass-through for now). **Re-verified 2026-09-24 (RV1.2).** The row's design, a plain proxy to Ollama, is superseded: `/api/pipeline` now runs the privacy pipeline and the governance gates before any provider. It answers over HTTP, with a 502 "provider request failed" when no provider is reachable, which is correct. The forwarding path is asserted by `tests/integration/test_pipeline_api.tk`.
<!-- end X4a.6.4 -->

## X4a.6.5

Status: **Done** — 2026-09-25

<!-- begin X4a.6.5 -->
**Wire moke → loke pipeline** — moke's chat sends to loke's `/api/pipeline`, loke proxies to Ollama, response flows back. Verify end-to-end from moke UI. **Reopened 2026-09-24 (RV1.2).** "Verify end-to-end from moke UI" cannot have been done in the current tree: moke does not link (MK21.16). **Done 2026-09-25: the first time this path has ever run.** `scripts/smoke_e2e.sh` runs a recording fake Ollama, loke and moke, and POSTs a prompt containing a synthetic email to moke's `/api/pipeline`. It asserts that the request succeeds end to end, that the model received only a placeholder (`[EMAIL_2e31_1]` on the run recorded), and that the user got the email back, restored by loke. With loke changed to send `res.original` to the model, it FAILED on the leak and on the restoration, which proves the leak check is live. It is in the gate's test step. Four defects stood in the way and are recorded separately: MK21.19, LS1.1v, F2.11 and T-48.
<!-- end X4a.6.5 -->
