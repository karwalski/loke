# AD1 — story evidence

Full text of the Done rows of epic AD1, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## AD1.2

Status: **Done** — 2026-09-28

<!-- begin AD1.2 -->
**Entity-level scoring with a recall floor** — False negatives leak identity, so recall is the decisive metric: set a high floor on direct identifiers and report precision as a utility cost, not as the headline. `packages/core/src/privacy/evaluation.tk` already implements correct precision/recall/F1 with zero-division guards but has no callers and no data source — wire it.

**Done 2026-09-28.** Entity-level scoring now lives in the production module, `core.privacy.evaluation`, instead of in each caller: `corpuslabels` reads a corpus case into labelled spans, `entityspans`/`valuespans` turn a layer's output into spans (NER reports values only, so they are placed wherever the pipeline would mask them), `scoretext` scores one text (recall = labelled entities overlapped by any detection, type-agnostic; false positives = merged detection regions overlapping no real PII, where masking an entity of a type loke has no detector for is not a cost), and `entityrecallbp`/`directrecallbp`/`entityprecisionbp`/`scoreline` report it, recall first. `isdirectidentifier` defines direct identifiers from `regulatory-defaults.md` (name, email, phone, national/tax ID, passport). **The floor:** `directrecallfloorbp()` = 92.50%, with its reason in the code: as high as the shipped regex layer holds on the corpus (52 of 56 direct identifiers it has a pattern for, 92.86%), so losing ONE more fails. `tests/integration/test_detection_recall.tk` now scores `regex.detect` through this module and asserts that floor via `meetsfloor` (which fails on zero labelled), keeps the 90% addressable floor, and prints precision as the cost. Two instrument defects found and fixed on the way: std.json decodes the corpus's escaped em dash as `u2014` (T-47), so labelled offsets in 12 texts were 4 bytes out (labels are now placed by value; exact-span recall 59.09% → 86.36%, now equal to the Python scorer), and merging overlapping detections by dropping one could call a region spurious when the dropped part covered the PII (now the union). **Evidence:** `tests/unit/privacy/test_evaluation.tk` (+30 assertions on the new functions: code-point→byte, overlap, direct set, floor edges 52/56 vs 51/56 vs 0/0, one-text scoring incl. the merge edge case, value placement). **Mutants:** email pattern reverted to lower-case only → direct recall 82.14% (46/56), the floor assertion and the 90% floor fail; `mergedetections` reverted to drop-on-overlap → 2 unit assertions fail. Both restored, checked with `cmp`. Figures: metrics-baseline, 2026-09-28. **Not done:** PERSON is a direct identifier but is not floored in CI, because only a model layer finds it and CI has none (it is measured in AD1.3); the four `AU_TFN` separator-format misses that keep the floor below 100% are not fixed; no `privacy evaluate` CLI (claims B5).
<!-- end AD1.2 -->

## AD1.4

Status: **Done** — 2026-09-28

<!-- begin AD1.4 -->
**Operating-point control** — The sidecar's `confidence_threshold` is declared in `packages/privacy-filter/models.json` and **never applied**: `/detect` and `/anonymise` return every classifier span regardless of score. Without it there is no operating point to tune and no precision/recall curve to report. Plumb it through `packages/core/src/privacy/sidecar_client.tk`, which currently returns unparsed response strings with no timeout or retry.

**Done 2026-09-28.** `core.privacy.sidecarclient` now sends the configured operating point and reads back the one applied. `shared.config` reads `privacy.privacy_filter_threshold` (a TOML string: std.toml has no float accessor at this pin) into `pfthreshold`; `sidecarclient.fromconfig` / `new(baseurl;threshold)` normalise it to the text Python prints for the float, and drop anything outside 0..1. When nothing is configured the client sends **no** threshold, so the sidecar's own default governs: `confidence_threshold` in `packages/privacy-filter/models.json` (0.0, with its justification in `_confidence_threshold_note`), or `LOKE_PF_THRESHOLD` at sidecar start (`server.py` `DEFAULT_THRESHOLD`). The client picks no number of its own. `detect`/`anonymise` post through `shared.reachability.localpost` (loopback only, text escaped, as VM1.6e did for Presidio) and answer a `$pfscan` with `ok`, `requested`, `applied`, `asrequested`, `suppressed` and `count`; `ok` is false for a dead, off-machine or non-scan answer, which also closes the fail-open finding `test_sidecar_client.tk` recorded (an absent sidecar read as a clean scan). The threshold travels as JSON number text, never an f64 (T-20). **Evidence:** `tests/unit/privacy/test_sidecar_threshold.tk` against `scripts/lib/http_recorder.py` (now answering `/detect` and `/anonymise` as the sidecar does, applying the threshold to spans scoring 0.95 and 0.4): the request CARRIES `"threshold":0.5`, the applied value and one suppressed span are read back, and with none configured none is sent and 0.0 is read back. Run against the **real sidecar** (model from the local Hugging Face cache, `HF_HUB_OFFLINE=1`, port 11359) with `LOKE_PF_LIVE_URL`: at 0 it reports both spans of the test text (scored 0.85 and 0.91), at 0.9 it reports applying 0.9 and drops the lower one, counted as suppressed; the sidecar's spaced JSON parses. **Mutant** (`requestbody` never sends the threshold): 7 recorder assertions and 2 live ones fail; restored and checked with `cmp`. `test_sidecar_client.tk` updated to the new API. claims.md B10 `absent` → `partial`. **Not done:** nothing in loke calls this client, so the operating point governs nothing loke sends (B9, AD1.7); no retry, and the timeout is std.http's; no precision/recall curve has been measured (AD1.2); the live check is not in CI because it needs the model locally.
<!-- end AD1.4 -->

## AD1.6

Status: **Done**

<!-- begin AD1.6 -->
**Enumerated bypass corpus — six classes** — Each has vendor or RFC authority and is independently testable (`docs/research/disclosure-measurement-findings.md` §14): (1) default TLS-interception do-not-decrypt exemptions, shipped enabled — test whether any provider endpoint falls in one; (2) certificate pinning in native apps and SDKs, where the documented remedy is *deliberate* loss of visibility; (3) split tunnelling, including URL-based exclusion shipped as a browser extension — test whether a user can exclude an API host without admin rights; (4) browser extensions, both as a bypass vector and as the only enforcement point surviving encrypted transport metadata; (5) **encrypted transport metadata — RFC 9849 TLS Encrypted Client Hello, Standards Track, March 2026, with OpenSSL support shipped**, against which SNI-based rules fail *silently*, plus QUIC/HTTP-3 and DNS-over-HTTPS; (6) direct-to-API egress with the caller's own credentials, for which **no vendor documents a reliable network-layer control**. loke additionally ships `--no-privacy` (`locales/en.json:390`) and its proxy requires opt-in client reconfiguration rather than intercepting anything. Publish as "enforced at N of 6, with these requiring endpoint or managed-policy co-deployment" — never as unbypassability.
<!-- end AD1.6 -->

## AD1.7

Status: **Done** — 2026-09-24

<!-- begin AD1.7 -->
**Wire Epic F3b's orphaned modules or withdraw the claim** — Ten multi-layer privacy modules have zero importers: `filter_registry`, `layer_config`, `consensus`, `filter_metrics`, `evaluation`, `sidecar_client`, `layer_health`, `entity_routing`, `org_policy`, `test_harness`. `privacy/pipeline.tk` imports none of them and uses its own `dedupentities()`. `consensus.tk:24 resolveoverlaps` ignores its `strategy` argument entirely and marks every detection `action:"mask"`, so the four named strategies exist only as display strings. Either connect them or mark the epic unimplemented.

**Done 2026-09-24 — withdrawn, not wired.** Re-verified: none of the nine product modules (`filter_registry`, `layer_config`, `consensus`, `filter_metrics`, `evaluation`, `sidecar_client`, `layer_health`, `entity_routing`, `org_policy`) is imported by any file under `packages/` or `src/` — only by its own unit test (and `evaluation` by the recall integration test); `test_harness` is now a test library driven by `tests/unit/privacy/test_harness_runner.tk` (AD1.8). Wiring them is epic-sized and is not what this row can honestly do in one step. **Withdrawn instead:** all eleven F3b rows, which were marked **Done**, are now **Partial** with what each module does and does not do; `docs/privacy-filters.md` states at the architecture overview that the composition is not wired; `docs/features-loke.md` and `README.md` already carried the caveat; claims.md B1–B10 already record every F3b claim as `absent`/`stub` and its section header is corrected. Nothing is claimed for multi-layer composition beyond "the modules exist". The consensus `strategy` defect stays recorded under B1/F3b.4 until someone wires the module.
<!-- end AD1.7 -->

## AD1.8

Status: **Done** — 2026-09-24

<!-- begin AD1.8 -->
**Un-exclude the existing harness** — `packages/core/src/privacy/test_harness.tk` holds seven real PII cases and is explicitly skipped by `scripts/run_tests.sh:25`, so it has never run in CI.

**Done 2026-09-24 — verified; the work itself landed with PL1.7/PL1.10 (e8a2194) and was never closed here.** `scripts/run_tests.sh` excludes exactly `packages/core/src/privacy/test_harness.tk` (a library module with no `main`), and `tests/unit/privacy/test_harness_runner.tk` drives all seven cases through `runtestcase`, `caseresults`, `formatresults` and `runalltests`; CI runs `./scripts/run_tests.sh .` (`.github/workflows/ci.yml:143`). **Checked against the old exclusion:** with the glob `*/test_harness*` restored, `find` returns no harness file at all, so the runner would be silently dropped. The harness was red on its first run (an empty results array, a non-terminating formatter, `>` for `>=`, an invalid TFN fixture), each fixed with a comment at the site. claims.md L4 updated.
<!-- end AD1.8 -->
