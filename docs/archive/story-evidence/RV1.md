# RV1 — story evidence

Full text of the Done rows of epic RV1, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## RV1.1

Status: **Done** — 2026-09-23, all 65 rows carry a verdict

<!-- begin RV1.1 -->
**The 65 T1–T14 rows** — Every one is marked Done under an epic preamble that demands runtime evidence: *"Tests verify runtime correctness — not just that files compile, but that functions return expected values for known inputs."* Several assert specific outcomes, e.g. T4.5 (*"gateway blocks RESTRICTED request when kill switch engaged"*), T10.1, T14.2 (*"POST to `/api/pipeline` with email in body returns anonymised prompt"*). Run them and record per-assertion results. Depends on the green build and on X7.

**Status detail — worked 2026-09-23.** All 65 rows now carry one of the three verdicts, and each verdict is written on its own row with the evidence. Result: **14 hold**, **51 reopened** — of which 37 cite a test file that is in `_archived-tests/` and therefore excluded from discovery, 12 cite a file that exists and imports nothing but `std.*`, and **2 were exercised against real code and found false** (T5.1, `core.storage.settings` binds the literal string `"now()"` into `updated_at`; T6.3, five assertions against `core.memory.decay`). The partition and its method are set out under **RV1.1 worked** above. `**Partial**` rather than Done because the 12 in bucket B become answerable as X7.2 de-stubs them, and each will then want a second look — this is the join, not the code review.
<!-- end RV1.1 -->

## RV1.2

Status: **Done** — 2026-09-24

<!-- begin RV1.2 -->
**The X4a verification claims** — X4a.3 and X4a.4 (*"Verify loke/moke API handlers compile and execute"*), X4a.5.1–5.8 (each claims a named module now passes semantic checks — cheap to re-check against the current 141 failures), X4a.6.1–6.5 (live Ollama health, model list, `/api/pipeline` proxy) and X4a.7.1–7.4 (runtime CORS behaviour; X4a.7.4 is literally titled *"Verified implementation"*). X4a.4 is also the cited evidence for retiring BUG-7, so a failure reopens that too. **Done 2026-09-24.** Every claim named was re-checked against the tree or the running server. **X4a.3** was false until today: three API routes and three pages crashed the server on every request (F10.36, now fixed and guarded). **X4a.4 and X4a.6.5 are reopened**, because moke cannot link (MK21.16). **X4a.5.1–5.8** hold, because the loke build compiles all 224 modules with 0 errors. **X4a.6.2–6.4** hold for the offline case, measured against the running server. **X4a.7.1–7.4** (CORS) hold: an allow-listed origin is echoed in `Access-Control-Allow-Origin`, a foreign origin gets no such header, and a preflight returns 204 with the allow headers. Checking CORS turned up something CORS does not cover. A hostile page's simple POST was still processed and forwarded to a provider. That is filed and fixed as GA2.6.
<!-- end RV1.2 -->

## RV1.3

Status: **Done** — 2026-09-25

<!-- begin RV1.3 -->
**X4b.3–X4b.18 and T15.1–T15.10** — 13 test suites each claimed to compile independently and return 0, written under that epic's own blocker note that *"a standalone `--no-web-glue` compilation mode is needed in toke before any test binary can be produced"*. Plus the runner, the CI badge and `docs/test-coverage.md`'s assertion counts — F10.2 already established the badge was meaningless. T15.9 claims *"100% of existing tests passing"* and T15.10 *">80% of source modules have at least one test file"*. **Done 2026-09-25.** Every named test file was matched against a full suite run. **Hold:** X4b.4, 6, 8 and 11 (every named suite exists and passes); X4b.3 (one suite moot, because its subject was deleted); and X4b.7 (two suites present under renamed files). **Downgraded,** each naming its missing files: X4b.5, 10, 12, 13, 14 and 15 are Partial, and X4b.9 is Reopened (four of five missing). T15.8 is true and was never run; its 106-assertion browser runner is now in the gate. T15.9 is true (173 of 173).
<!-- end RV1.3 -->

## RV1.4

Status: **Done** — 2026-09-25

<!-- begin RV1.4 -->
**The governance and privacy runtime claims** — GA1.1–GA1.4 and GA1.8 (pipeline, restoration, kill switch, audit logging, policy evaluation wired into the browser handler; GA1.5–GA1.7 and GA1.9 are already reopened), GA2.1 (keychain-only keys *"never written to disk, never appear in logs"*), GA2.4 (*"no PII appears in any log, console output, or error message"*), GA2.5 (binds `127.0.0.1` only), GA3.1–GA3.7 (ARIA, graduated warnings, cost estimate, cancel in-flight, thumbs-down), NC1.4–NC1.6 (schema actually sent, no fabricated values rendered, per-card provenance — BG1.1 and BG1.3 exist to re-verify exactly this). **Partial 2026-09-24.** Checked against the running server. **GA2.5 was false:** the server listens on every interface and the `host` setting is ignored. It is now Blocked on upstream T-43, and claim K7 is corrected to `stub`. **GA2.1 was false in practice:** keys already in `settings.json` are never migrated, and until X4.7 they were the only keys read. It is reopened, with claim A9 at `partial`. **GA2.4 holds** for the forward and failure paths: a probe email and card number reached no log and no file under `~/.loke`. Found on the way: GA2.6 (a hostile page could drive the POST routes) and GA2.7 (DNS-rebound reads), both fixed. **Not yet re-checked:** GA1.1–1.4 and GA1.8, which have integration tests (`test_request_path_e2e.tk`, `test_pipeline_api.tk`) but have not been read against their row text; GA3.1–3.7, which are UI behaviours needing a browser; and NC1.4–1.6. **Update later on 2026-09-24: GA3.1–3.7 re-checked by reading.** None of them can be exercised, because they live in moke's chat template and moke has no binary. GA3.1 and GA3.3–3.7 are wired and move to Partial on that ground. **GA3.2 is reopened**: its warning and block levels behave exactly like advisory, and the RESTRICTED "review before sending" warning fires after sending. **Update 2026-09-25: GA3.1–3.7 are now exercised in a real browser** (`scripts/smoke_ui.sh`, in the gate). GA3.2 was fixed, and all seven are Done. **Done 2026-09-25: every named claim has been re-checked.** **GA1.1, GA1.2 and GA1.4** hold, exercised end to end by `scripts/smoke_e2e.sh`: the model received only `[EMAIL_…]`, the user got the address back, and the response reports `"audited":1`. That test FAILS if loke sends the original text. **GA1.3** holds: the 403 guard is asserted in three states in `test_kill_switch.tk`, and `test_kill_switch_e2e.tk` covers it; the timed-release defect found on the way is GA5.28. **GA1.8** holds via `test_policy_evaluation_e2e.tk`; the require-approval silence found on the way is GA5.26. **GA2.x and GA3.x** are recorded above. **NC1.4–1.6** hold by reading `dashboard.tkt`: no "realistic sample values" instruction is left in the dashboard or chat prompts, no `Math.random() * 900` fallback is left, "computed locally" is printed only on the resolved-card paths, and cards are marked `no-data` or `unresolved` otherwise. The gate's "card provenance vocabulary" check backs that up.
<!-- end RV1.4 -->

## RV1.5

Status: **Done** — 2026-09-25

<!-- begin RV1.5 -->
**The measurement claims** — F3.1 (*"10MB/s target"* regex detector), F3.9 (*"100% coverage"* privacy test harness, which AD1.8 records has never run because `run_tests.sh:25` skips it), F10.1 (the build refuses to link an incomplete build — confirm it fires at 141 failures rather than silently linking), F10.5 (*"type-check went 167 to 246 passing"*, re-measurable and contradicted by 58/199), X6.4 (the corrected coverage statement, honest only once tests run), VM1.5 (numbers out of CI, needs a CI run that gets past compilation). **Done 2026-09-25.** All six re-checked. F3.1: detection is asserted, and its throughput was measured under F3.1a. F3.9 is downgraded to Partial, because the harness runs but "100% coverage" was never measured. F10.1 was exercised by a real refused link. F10.5's figure is marked historical. X6.4 and VM1.5 stand, as recorded on 2026-09-24.
<!-- end RV1.5 -->

## RV1.6

Status: **Done** — 2026-09-24

<!-- begin RV1.6 -->
**F8.1–F8.4** — mDNS pairing, TLS 1.3 mutual auth with certificate pinning, remote model execution and the Exo integration, all four Done under an epic notice that simultaneously said they *"still need a compiler"*. TLS mutual auth with pinning is a security claim; it does not get to stay Done on inspection. **Done 2026-09-24.** All four re-verified against the tree, and none stays Done. F8.1 and F8.2 were already **Reopened**. F8.3 and F8.4 are reopened now: `core.companion.executor` and `core.companion.exo` compile and have **zero importers**, so remote execution, router integration, the privacy pipeline on that path and cluster monitoring are all absent at runtime. Two latent defects are recorded in F8.3 for whoever wires it: the prompt is sent as given, and every parsed reply is `ok:true`.
<!-- end RV1.6 -->

## RV1.1a

Status: **Done** — 2026-09-24

<!-- begin RV1.1a -->
**The inverse direction — open rows that are done** — RV1 as written only reopens Done rows. Confirmed cases: **LS1.1a** (11 of 13 landed), **GA5.1** and **GA5.2** (both fixed in `audit.tk`), **X8.5** (its hold cited NC1.9, which is Done), **MK21.3a** (`std.zip` exists now). Also **X4.2** claims delivery of a pre-push hook that `.git/hooks/` does not contain — a reopen in the other direction, found the same way **Done 2026-09-24.** Each case named here was re-checked against the tree rather than the row text. LS1.1a, GA5.1, GA5.2 and X8.5 all carry **Done** now. MK21.3a is no longer held, because `std.zip` and `std.xlsx` exist at the pin; the import itself is still not built, so the row is correctly open and unblocked, not Done. X4.2 is true now: `githooks/pre-push` exists and `scripts/install-hooks.sh` sets `core.hooksPath`. `quality-gate.sh` step checks fails when that setting is absent, so the claim can no longer go false silently. The same inverse sweep closed nine F10 rows on 2026-09-23 (F10.23a–g, F10.12a, F10.30), which were open only because nobody had marked them. Finding more cases like this is ongoing RV1 work and is not tracked under this row.
<!-- end RV1.1a -->

## RV1.7a

Status: **Done** — 2026-09-23

<!-- begin RV1.7a -->
**Repair the table schema before anything is derived from it** — Every story row gets exactly 4 columns; the 38 rows in G1–G4 and AG1 gain a real status column instead of a `**[Done]**` buried in the description; no unescaped `\|` inside a cell; and status is drawn from a closed set — blank, `Spec done`, `Done`, `Reopened`, `⏸ On hold — <reason>`, `Blocked — <ID>`, `Queued behind <ID>`, `Partial — <reason>`. Rationale belongs in the description, not the status cell. **Nothing downstream is derivable until this holds**, which is why it is split out of RV1.7

**Status detail — done 2026-09-23.** All 629 story rows now carry four cells and a closing `\|`. The three-column tables were G1, G2, G3, G4, AG1, M1, M2 and X5 — 40 rows, not the 38 estimated, because M1 and M2 were missed; 39 of the 40 carried `**[Done]**` and M1.7 did not, so it is now blank. AG1.7 was the one row with genuinely unescaped `\|` (`instant\|patient\|background`), which is why the earlier parse thought it carried no `[Done]` when it does. F10.7, F10.11, RS1 and RS2 had no closing `\|` at all. 47 status cells held rationale too long for the column; every one was moved verbatim into the Summary after `**Status detail:**`, and the transformation was checked to lose no word. `Spec done` is removed from the legend rather than kept on zero rows, and `Superseded by <ID>` is added because one row needed it.
<!-- end RV1.7a -->

## RV1.7b

Status: **Done** — 2026-09-23

<!-- begin RV1.7b -->
**Generate the SUMMARY and gate the schema** — [`scripts/check_backlog.py`](../../../scripts/check_backlog.py), wired into `scripts/quality-gate.sh`. Seven checks: the four-cell schema and the closed status vocabulary; the SUMMARY regenerated from the rows between the `SUMMARY:BEGIN` and `SUMMARY:END` sentinel comments and diffed (`--fix` rewrites it); legend closure both ways; one live census per denominator per unit; a hold on a story that is already Done; cross-reference liveness including cycles; and error/module ladders, which must not fork. It does **not** judge whether a Done marker is true — that is RV1's human work, and a script claiming to do it would be the fourth thing in this repository that cannot fail. Proven able to fail against a deliberately broken copy.
<!-- end RV1.7b -->

## RV1.7

Status: **Done** — 2026-09-24

<!-- begin RV1.7 -->
**Reconcile the document with itself** — The SUMMARY table and the story rows disagreed on the test suite (`53 \| 0` against 65 individually Done). Add a rule to the top of this document: the SUMMARY is derived, never hand-maintained, and a Done marker for runtime behaviour must name the command that exercised it. Consider a `scripts/check_backlog.py` that fails when the two disagree — the reconciliation script the retired `progress.json` was supposed to have and never got. **Done 2026-09-24.** Both halves are in place. The SUMMARY is derived from the rows and the gate fails on drift; that is RV1.7b, `scripts/check_backlog.py`, and it has been proven able to fail. The rule that a runtime **Done** must name its evidence is now in this document's legend, under "What a **Done** marker must carry". It is deliberately a reviewer rule and not a check, because no script can tell whether a named test asserts what a row claims.
<!-- end RV1.7 -->
