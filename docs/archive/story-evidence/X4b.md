# X4b — story evidence

Full text of the Done rows of epic X4b, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## X4b.1

Status: **Done**

<!-- begin X4b.1 -->
**Archive legacy loke test files** — Move the 156 existing test files from `tests/unit/`, `tests/integration/`, and `tests/e2e/` into `_archived-tests/loke/`. Preserve directory structure. These files are syntactically valid v3 but cannot compile due to unresolvable module imports and broken test framework references. Keep the `.tkc.md` companion files alongside their test files — they document intended test behaviour and serve as specs for rewriting. Add a `_archived-tests/README.md` explaining the archive reason (v3 migration, test framework gap) and that companion files contain the canonical test specifications.
<!-- end X4b.1 -->

## X4b.3

Status: **Done**

<!-- begin X4b.3 -->
**Privacy pipeline tests** — Write new test files for the privacy subsystem: `test_regex_detector.tk` (email, phone, SSN, credit card, IP, AU TFN/ABN patterns — assert detection and non-detection), `test_ner_detector.tk` (name/place/org detection via local SLM — assert entity extraction from sample texts), `test_placeholder_store.tk` (store placeholder, retrieve, reverse — assert round-trip fidelity), `test_pipeline_orchestrator.tk` (full pipeline: raw text → detect → anonymise → assert no PII in output, assert restoration produces original), `test_guardian.tk` (assert guardian prompt injected into every LLM call). Use `.tkc.md` companion files from archived tests as specifications. Target: 5 test files, each with 10+ assertions. **Re-checked 2026-09-25 (RV1.3).** Four of the five named suites exist and pass. `test_ner_detector` does not exist, and its subject was deleted under PL1.6, so the suite is moot.
<!-- end X4b.3 -->

## X4b.5

Status: **Done** — 2026-09-25

<!-- begin X4b.5 -->
**Governance tests** — `test_gateway.tk` (submit request, assert policy decision), `test_rules_engine.tk` (evaluate conditions, AND/OR/NOT), `test_policy_loader.tk` (load from file/URL, merge), `test_incidents.tk` (create/resolve/list), `test_ownership.tk` (assign/get/missing roles), `test_consent.tk` (record/check consent), `test_dsar.tk` (access/erasure requests), `test_kill_switch.tk` (enable/disable/check blocked), `test_scorecard.tk` (compute governance score). Target: 9 test files. **Re-checked 2026-09-25 (RV1.3).** Eight of the nine named suites exist and pass. `test_policy_loader.tk` exists nowhere in the tree. **Done 2026-09-25.** `tests/unit/policy/test_policy_loader.tk` was written against the real `core.policy.loader`, and **it found two defects, both fixed.** (1) Every policy document loaded with its name and **no rules**: the regulations were read with `json.getregulations`, an untyped ABI name (T-32) that returned nothing. They are now read with `json.dec`/`json.arr`/`jx.strvalue`, for both files and URLs. (2) `sensitivityrank` matched only lowercase names, so RESTRICTED, CONFIDENTIAL and PUBLIC in capitals, as most of the codebase writes them, all ranked 0. It is now case-insensitive, and so is `severityrank`. Both assertions failed against the old module. The test also covers `evaluate` matching one rule, none and two. All nine named suites now exist and pass.
<!-- end X4b.5 -->

## X4b.9

Status: **Done** — 2026-09-26

<!-- begin X4b.9 -->
**Agent & MCP tests** — `test_agent_types.tk` (type construction, defaults), `test_scheduler.tk` (check due, trigger types), `test_sandbox.tk` (permission checks, file/http access), `test_mcp_protocol.tk` (request/response encoding), `test_mcp_permissions.tk` (tool allow/deny, TOML parsing). Target: 5 test files. **Reopened 2026-09-25 (RV1.3).** `test_scheduler` passes, and the agent types suite exists as `agents/test_types.tk`. `test_mcp_permissions`, `test_mcp_protocol` and `test_sandbox` exist nowhere, and the sandbox has real defects (AG1.10). **Progress 2026-09-25.** `tests/unit/mcp/test_mcp_protocol.tk` was written against the real `core.mcp.protocol`, and every builder's output is decoded again. **It found a defect:** the tool-result, tools-list and initialise builders escaped only `"`. A backslash in tool output was read as an escape (`C:\\tmp\\x` came back as `C:tmpx`), and a newline went into the JSON string raw, which strict MCP clients reject. All four builders now use `jx.escape`. With the old module, 2 assertions failed. **Remaining:** `test_mcp_permissions`, and `test_sandbox`, which waits on AG1.10. **Progress, later 2026-09-25.** `tests/unit/mcp_broker/test_permissions.tk` was written against the real `mcpbroker.permissions`. It checks TOML parsing of two server sections (allow list, deny list, rate limit, privacy flag) and the decision for server-prefixed tools: allow-listed allowed, unlisted refused, denied refused, no allow-list means undenied allowed. With the deny check disabled, it failed. Four of the five named suites now exist and pass. `test_sandbox` waits on AG1.10. **Done 2026-09-26.** AG1.10 fixed the sandbox, and `tests/unit/agents/test_sandbox.tk` is the fifth suite. It covers permission checks for read, write, model and http grants; a granted and a refused file read; and a refused fetch. It fails 8 assertions with the old matching. A GRANTED fetch is not exercised: a dead endpoint returns `$ok` with a nil body (T-15), and the test must not reach the network. All five named suites exist and pass.
<!-- end X4b.9 -->

## X4b.10

Status: **Done** — 2026-09-27

<!-- begin X4b.10 -->
**CLI & companion tests** — `test_commands.tk` (parse command-line args into command struct), `test_session.tk` (create/activate/find sessions), `test_init.tk` (environment checks), `test_companion_discovery.tk` (discover/confirm/reject devices), `test_exo.tk` (health check, model list). Target: 5 test files. **Re-checked 2026-09-25 (RV1.3).** `test_commands` and `test_session` pass. `test_companion_discovery`, `test_exo` and `test_init` exist nowhere; the companion modules also have no importer (F8.3, F8.4). **Done 2026-09-27.** The three missing suites exist and pass, and writing them found five defects. `tests/unit/companion/test_companion_discovery.tk` has 20 assertions: browse honestly finds nothing (std.mdns is a stub), and a device is saved, confirmed as a paired companion and rejected. **Defect, security:** `generatepairingcode` built the confirmation code from the first six characters of the certificate PEM, which always begins `-----BEGIN`, so every device was offered the same known code. It is now six digits from 32 random bits; a constant code fails the test. `savecompanion` matched a user-sum result and returned true whatever happened (T-18); it now uses `std.db` with bools. `confirm` and `reject` are added. `tests/unit/companion/test_exo.tk` has 14 assertions: a dead Exo's health check and cluster are false and empty, and a cluster body yields its nodes, each node's model list, memory, total and summary. **Defects:** the total was 9.3e18 for 192 + 64 GB, because `json.getf32` does not answer a usable f32, so memory is read through typed `json.f64`. A malformed body crashed the untyped accessors (LS1.1w), so a shape check now runs first. Zeroing the memory read fails 2 assertions. The port probe added before the health check is defensive and was not caught by mutation: `http.get(url)` on a closed port returned an error here rather than a nil `$ok`. `tests/unit/cli/test_init.tk` has 9 assertions: profile path per shell, the snippet, the decision whether a profile needs it (so init is safe twice; mutation fails 2), and a closed-port Ollama check. It never calls `run()`, which writes the user's real shell profile. **Defects in `run()`:** `configdircreated` was never set and every error was pushed into a discarded array (T-24); both are fixed but not exercised, for that reason. All five named suites exist. The companion modules still have no importer (F8.3, F8.4).

**Correction, 2026-09-27.** The Done above relied on `test_commands` and `test_session` passing, and both were stubs: they declared their own functions and asserted them against themselves. Both now run against the real modules. `test_commands` drives `cli.commands.parse` with real argv (22 assertions). `test_session` uses `cli.session` on a migrated store (22 assertions), and **it found that no CLI session had ever been stored**: the module wrote to the browser's `sessions` table, which has another shape, and hid every failure behind T-18. It also spliced the session name into its SQL. Fixed with its own `cli_sessions` table (migration **33**), bound parameters, and bools. `switchto` refuses an unknown name before deactivating the current session, and `new` reports a failed creation. The old module crashes the new test. So the Done now stands on all five suites exercising production code.
<!-- end X4b.10 -->

## X4b.12

Status: **Done** — 2026-09-25

<!-- begin X4b.12 -->
**Integration tests** — `test_pipeline_api.tk` (HTTP POST with JSON body → assert anonymised response, assert audit trail written), `test_health_api.tk` (health endpoint returns status/version), `test_mcp_roundtrip.tk` (tool discovery → invocation → response). These require a running loke instance; document setup in test file comments. Target: 3 test files. **Re-checked 2026-09-25 (RV1.3).** `test_pipeline_api` passes. `test_health_api` survives only in `_archived-tests`, and its subject is covered by `tests/unit/browser/test_health_handler.tk` and by `scripts/smoke_serve.sh` over real HTTP. `test_mcp_roundtrip` exists nowhere. **Done 2026-09-25.** `tests/unit/mcp_toke/test_mcp_roundtrip.tk` drives the mcp-toke server through `handlerequest`, the function its listener calls per line: initialize, tools/list, tools/call, an unknown method, and four malformed lines. **It found that ONE malformed line crashed the server** (SIGSEGV). `parserequest` reported the failure as a `!$lokeerr`, T-18 read it as `$ok`, and dispatch ran on garbage. Worse, `json.dec` accepts `{not json` and reading its result crashes (T-51), so the decoder's verdict could not be the guard. **Fixed:** `wellformed` checks bytes with `str.charat` (a single `{...}`, braces and brackets balanced outside strings, nothing after it), then `isrequest` requires a decodable object with a `method`. Anything else is answered `-32600 Invalid Request`. With the old `server.tk`, the test crashed. **Also found:** the moke tree compiles its own copy of mcp-toke, so a test linked moke's STALE mcptoke objects and the fix was not in the binary. `run_tests.sh`'s stale-build guard now checks every root the moke tree compiles.
<!-- end X4b.12 -->

## X4b.13

Status: **Done** — 2026-09-25

<!-- begin X4b.13 -->
**moke core tests** — `test_cost_comparison.tk` (estimate cloud cost, compute savings, accumulate session), `test_tier_visualiser.tk` (tier stats construction, JSON serialisation), `test_console_log.tk` (append log entry, session log structure), `test_profiler.tk` (column type inference, PII candidate, format profile output), `test_ddl.tk` (dashboard card construction, JSON serialisation, validation). Target: 5 test files. **Re-checked 2026-09-25 (RV1.3).** Four of the five named suites pass. `test_console_log.tk` exists nowhere; moke's console log is exercised only through `scripts/smoke_e2e.sh`. **Done 2026-09-25.** `packages/moke/tests/test_console_log.tk` was written against the real `moke.consolelog`. It checks append without mutating the input, known disclosure counts serialising as numbers and unknown ones as null, the three-valued flags, stage display names and the formatted line. With `withfieldcount` changed to ignore its argument, it failed.
<!-- end X4b.13 -->

## X4b.14

Status: **Done** — 2026-09-27

<!-- begin X4b.14 -->
**moke feature tests** — `test_streaming.tk` (session event tracking, JSON output), `test_governance.tk` (regulatory preset lookup, risk classification), `test_companion_simulator.tk` (cluster status, model list), `test_routing_explainer.tk` (decision trace formatting), `test_agents_status.tk` (agent status construction, panel state). Target: 5 test files. **Re-checked 2026-09-25 (RV1.3).** Four of the five named suites pass. `test_companion_simulator.tk` exists nowhere. **Done 2026-09-27.** `packages/moke/tests/test_companion_simulator.tk` (23 assertions) is the fifth suite. The simulator has no cluster status or model list; it models one device, a scan, discover, pair and offload state machine, and the model offloaded. Those are asserted: each transition and its event, the device, the offloaded model and its figures, and the JSON. **It found a defect:** `tojson` wrapped `jx.escape`'s already-quoted output in a second pair of quotes, so every string went out as `""Mac Studio (Office)""`, which is invalid JSON. That is the same defect as DA1.8. It is fixed; the old code fails 3 assertions. Nothing renders this JSON yet, so nothing had compensated. All five named suites exist and pass.

**Correction, 2026-09-27.** The Done above counted four suites that were stubs: `test_streaming`, `test_governance`, `test_routing_explainer` and `test_agents_status` declared their own subjects. All four now run against the real modules (X7.2). So the Done now stands on five suites that exercise production code.
<!-- end X4b.14 -->

## X4b.15

Status: **Done** — 2026-09-25

<!-- begin X4b.15 -->
**moke pipeline panel tests** — `test_pipeline_stages.tk` (all 9 stages defined, labels, status symbols), `test_emitter.tk` (start/complete/skip/error stage events, finalise run with totals), `test_history.tk` (add run, recent, evict, last). Rewrite from archived `pipeline_panel_test.tk` companion spec. Target: 3 test files. **Re-checked 2026-09-25 (RV1.3).** `test_pipeline_stages` passes. `test_emitter.tk` and `test_history.tk` exist nowhere. **Done 2026-09-25.** `tests/unit/pipeline/test_emitter.tk` and `test_history.tk` were written against the real `core.pipeline.emitter` and `core.pipeline.history`. The emitter test checks start, complete, skip and error events; `finalise` totalling durations; and an errored stage making the run an error. The history test checks the bound, that the OLDEST run is the one evicted, `recent` and `last`. Mutated so that `finalise` ignored errors and `add` never evicted, they failed 1 and 2 assertions.
<!-- end X4b.15 -->
