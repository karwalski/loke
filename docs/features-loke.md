# loke — Feature Document

**Version:** 0.4.0 · **Revised:** 2026-12-24
**License:** Apache 2.0

loke is a locally-run intelligence layer between users and external LLMs. This is the feature reference;
the [README](../README.md) says what to use first.

> **A listing here is not evidence that a feature is wired.** Where a module exists but nothing calls it,
> the section says so. The mapping from claim to code to proof is [claims.md](claims.md), and figures are
> published only in [metrics-baseline.md](metrics-baseline.md).

---

## Architecture

loke has four layers, written in toke and compiled to native binaries.

```
MOKE DEMO LAYER          — Reference application exercising platform APIs
APPLICATION LAYER         — Browser mode, CLI mode, policy engine, onboarding, MCP
PLATFORM LAYER            — HTTP server, plugins, UI shell, i18n, error handling
FOUNDATION LAYER          — Privacy pipeline, token optimiser, router, cache, storage, audit, governance, agents, memory
```

---

## Foundation Layer

### Privacy & Anonymisation Pipeline

Multi-layer detection system applied to outbound data on the fallback path before it reaches an external LLM.
It reduces what is disclosed; it does not ensure that everything sensitive is found — see
[threat-model.md](threat-model.md) §10.6 and [architecture.md](architecture.md) §4.2.

**Detection Layers:**

| Layer | Module | Description | Confidence |
|-------|--------|-------------|-----------|
| Regex | `core/privacy/regex.tk` | 22 deterministic patterns: email, phone (AU/US), credit card, IP, TFN/ABN, SSN, URL, API key, Medicare, National Insurance number, GB driver number, and (only after their label) BSB, bank account, CRN, passport, driver licence, super member number, NHS number, sort code, NRIC/FIN | 0.60–0.99 |
| Local NER | `core/privacy/ner.tk` | SLM-based named entity recognition via Ollama — contextual understanding of names, organisations, addresses | Configurable |
| Presidio | `core/privacy/presidio.tk` | Microsoft Presidio via REST API (optional sidecar) — 180+ entity types, enterprise-grade | Configurable |
| Sidecar | `core/privacy/sidecar_client.tk` | OpenAI Privacy Filter model (1.5B params) on port 11435 — detect and anonymise via local inference | Model-dependent |

**Consensus Strategies** (`core/privacy/consensus.tk`):

| Strategy | Behaviour | Best For |
|----------|-----------|----------|
| `most-restrictive` (default) | Union of all detections — if any layer flags it, it's masked | Regulatory compliance, maximum safety |
| `first-match` | Highest priority layer wins on overlaps | Performance-sensitive deployments |
| `unanimous` | All layers must agree | Minimising false positives |
| `majority` | >50% of layers agree | Balanced deployments with 3+ layers |
| `confidence-weighted` | Mean of each layer's confidence meets `privacy.consensus_threshold` (default 0.5) | Tuned deployments with measured layers |

Set with `privacy.consensus_strategy` in `config.toml`; an empty or unrecognised name is applied as
`most-restrictive`. The voters are the layers that completed a scan of the text. Every strategy but
`most-restrictive` can leave something a layer detected unmasked.

**Entity Routing** (`core/privacy/entity_routing.tk`): `[[privacy.entity_routing]]` in config.toml names, per entity type, the layers whose detections of it are accepted, with fallback layers for when those are unavailable. Nothing is routed by default, and the regex layer's detections are never dropped by a route.

**Layer Health** (`core/privacy/layer_health.tk`): Monitors availability of each layer. System degrades gracefully — remains operational with at least one layer available. Reports HEALTHY or DEGRADED status.

**What is wired.** `pipeline.run` runs its layers from `filter_registry.tk` and applies `[[privacy.layers]]`,
`[[privacy.entity_routing]]` and `privacy.consensus_strategy` from `config.toml`.

- The privacy-filter sidecar is a layer when `privacy.privacy_filter = true`.
- `loke privacy add-model`, or the settings page, registers a token classifier as a further layer. It can only
  add to what is masked. ONNX models are not supported.
- An organisation policy, `~/.loke/loke.policy.json` (`org_policy.tk`), is applied over `config.toml` on every
  run and can only make privacy stricter. loke does not distribute it, and the user can delete it.
- `mcp-broker` and the agent executor use the default registry and the organisation policy, but read none of
  the `config.toml` layer settings.
- `template.tk` has no importer.

Each setting and the test behind it: [privacy-filters.md](privacy-filters.md).

**Pipeline Orchestrator** (`core/privacy/pipeline.tk`): Sequences all layers, deduplicates overlapping detections, escalates sensitivity classification (PUBLIC → INTERNAL → CONFIDENTIAL → RESTRICTED), generates reversible placeholders, injects guardian prompt.

**The browser request path uses this orchestrator.** `POST /api/pipeline` scans the text and any
`system_prompt` with `core.privacy.systemprompt.runforward`, refuses with 503 when no detection layer completed
or the configuration is refused, and calls the kill switch, governance policy, audit, optimiser, cache, router
and response restoration. Other callers: `loke ask`, `loke proxy`, `loke privacy evaluate`, the MCP broker, the
MCP server and the agent executor.

**Placeholder System** (`core/privacy/placeholder.tk`): Generates `[ENTITY_TYPE_N]` tokens (e.g.
`[EMAIL_1]`, `[PERSON_2]`). Stores original → placeholder mapping. Restores placeholders in LLM responses
to original values.

`privacy.surrogate_scope` sets how long a token stands for a value: `per_request` (the default) or
`per_session`. `privacy.surrogate_style` is `opaque_token`; type-consistent surrogates and a global scope are
not built. Each disclosure record names the scope and style used. The mapping store
(`core/privacy/placeholder_store.tk`) seals each mapping with AES-256-GCM.

**Evaluation Mode** (`core/privacy/evaluation.tk`): Measures layer quality against labelled datasets — precision, recall, F1 score per layer. Invoked by `loke privacy evaluate --file <file>`, which reads the corpus JSONL or a `[{text, entities: [{start, end, type}]}]` JSON array (F3b.9). loke's `/evaluate` page shows each layer's detections on a sample text side by side (`POST /api/evaluate`), without values, with the detections entity routing did not accept, and scores a labelled file of either format per layer.

**Metrics** (`core/privacy/filter_metrics.tk`): Records, for each request, every layer's detection and accepted counts, counts and confidences by entity type, and measured time, with the consensus outcome; returned by `/api/pipeline` and bound into the audit hash chain (F3b.10). moke's governance page shows their aggregates (detections by layer per day and by entity type, agreement rate between layers, scan latency p50/p95/p99 by layer) from `GET /api/layermetrics`, over a selectable window (24 hours, 7 days, 30 days, all time). The same body is the `layer_metrics` tool of loke's MCP server (`mcp-toke`), which no loke process serves yet (MK6.20). Each resolved detection is recorded too, as its type, the layers that found it and the action taken, never its value.

---

### Token Optimisation

| Component | Module | Savings | Description |
|-----------|--------|---------|-------------|
| TOON serialiser | `core/optimiser/toon.tk` | not measured | Converts JSON to compact TOON format with type detection and abbreviation. The saving computed in code is a character-length ratio, not a token count |
| LLMLingua | `core/optimiser/llmlingua.tk` | not measured | REST client for adaptive prompt compression. **The sidecar is not bundled**, so this path is inert out of the box |
| Semantic cache | `core/optimiser/cache.tk` | not measured | Vector-store backed prompt cache — embedding similarity (0.92 threshold), 24h TTL, auto-eviction. Hit rate depends entirely on the workload |
| Token budget | `core/optimiser/budget.tk` | — | Daily/weekly/monthly limits with pre-flight cost estimates |

**No saving is published, because none has been measured.** Earlier figures are withdrawn; see
[metrics-baseline.md](metrics-baseline.md). The method is in
[research/toon-benchmark-methodology.md](research/toon-benchmark-methodology.md) (**VM1.7**).

---

### LLM Router

**Intent Classification** (`core/router/intent.tk`): Keyword and pattern cascade. Categories: chat, code generation, code review, summarisation, classification, NER, embedding, data analysis.

This is a set of substring checks, not an embedding model, and its latency has not been measured.

**Sensitivity Scoring** (`core/router/sensitivity.tk`): Derives PUBLIC / INTERNAL / CONFIDENTIAL / RESTRICTED from PII detection and content analysis.

**Model Selection** (`core/router/selector.tk`):
- Decision factors: task type, sensitivity, latency tolerance, cost constraints, model tier
- Model registry: Ollama, Anthropic (Claude), OpenAI (GPT-4o), Google (Gemini), Mistral, OpenRouter, local inference
- Context windows: Claude (200K), GPT-4o (128K), Qwen-72B (128K), Qwen-7B (32K)

**Strategies:** cheapest-adequate, fastest, best-quality and local-first (`core/router/strategy.tk`), selected
with `[routing] strategy`. They rank the models already permitted. The adequacy floor is a fixed constant, not
a measured quality threshold.

**Latency Tolerance** (`core/router/latency_router.tk`): three tiers — `interactive`, `considered`,
`background` (`:18-49`). Unlocks larger models for non-urgent tasks.

The latency budgets are declared constraints. Nothing has been timed on target hardware (**VM1.4**).

**RouteLLM Integration**: REST client for external cost-signal routing (`core/router/routellm.tk`).

Nothing calls this client. The cost and quality figures once quoted for it are withdrawn.

---

### Storage & Audit

**Database** (`core/storage/db.tk`): SQLite via ooke native bindings. WAL mode, numbered migrations,
parameterised queries (no string concatenation).

> **Encryption at rest is not currently active.** The toolchain links plain SQLite, so the database is
> **plaintext on disk**; rely on full-disk encryption. `core.storage.db.dbencryptionavailable()` returns `false`,
> and the compliance check reports it.

**OS Keychain Integration** (`core/storage/keychain.tk`, `core/config/keychain.tk`): API keys are stored in the
macOS Keychain. A key found in `settings.json` is moved there on first read, and removed from the file only
after it reads back equal. Expiry validation is not built (**GA2.1**).

**Audit Trail** (`core/storage/audit.tk`): One row per AI call is specified. Records: event type, use
case, model, provider, sensitivity, risk tier, token counts in and out, cost, duration, correlation ID,
and the time of the insert in epoch milliseconds. Never stores prompt/response content or placeholder values.

**Who writes to it.** The browser route, `loke ask` and `loke proxy` record each dispatch and its outcome, with a
disclosure record reserved before the send. Refusals, approval holds and kill-switch changes are recorded too. The
MCP broker records refusals but not forwarded calls (**F3b.19**). Triggers reject `UPDATE` and `DELETE`.

**It is a hash chain for tamper detection, within a limit.** Each row's digest is sha256 over the previous
row's hash and every field; `loke audit verify` names the first row that no longer matches. The chain is unkeyed
and unanchored, so someone who can write the file can rewrite a row and recompute every hash after it.

**What it does not show.** The policy decision, detected types and counts, layers scanned and approval outcome are
kept beside it in `decision_trace`, which is not append-only and not in the chain. The records show what was
detected and decided, not that the masking was complete. They do not show that a control ran throughout a period:
nothing attests the host clock.

**Log Redaction** (`core/privacy/logsanitiser.tk`): All log output passes through an auto-redaction filter (GA2.4). Emails, phone numbers, API keys, authorization tokens, passwords, and other sensitive values are replaced with `[REDACTED]` before reaching any log destination. Debug mode is subject to the same redaction rules as production.

**Settings Store** (`core/storage/settings.tk`): Namespaced typed key-value (string, int, bool, float, JSON).

**Vector Store**: ooke native bindings for semantic cache and memory palace.

**Ephemeral Store**: In-memory key-value with auto-expiry, no disk serialisation. Scoped per-session.

---

### Governance Gateway

**Policy Engine** (`core/governance/policy.tk`): Risk classification (low/medium/high) based on sensitivity × use case risk × cost. Decisions: allow, allow-with-warning, require-approval. Controls escalate with risk: anonymisation → audit logging → guardian prompt → human preview → cost confirmation → explainability trace.

**Kill Switch** (`core/governance/kill_switch.tk`): Global, per-provider, per-use-case, per-agent scope. Engage with reason and auto-release time. Persisted to settings with chain-of-custody metadata. Checked before every AI call.

**Use Case Registry** (`core/governance/types.tk`): Built-in categories: chat-completion, code-generation, code-review, summarisation, data-analysis, translation, classification, agent-task, mcp-tool-call. Schema: ID, name, risk level, purpose, approved models, owner.

**Decision Trace** (`core/governance/trace.tk`): A structure describing the pipeline path — original
input, PII detected, anonymisation, compression, risk classification, policy decision, model, provider,
prompt sent, response received, de-anonymisation. **What is persisted is the decision, not the path**
(GA5.5): the browser route writes one `decision_trace` row per outcome with the policy decision, risk tier, entity types and counts, layers scanned
and skipped, approval outcome and kill-switch state. Input, prompt, response and output are excluded by design; the compression and de-anonymisation flags are never set.

**Monitoring** (`core/governance/monitoring.tk`, `core/governance/incidents.tk`): an incident register with P0–P3 severity levels, open/investigating/resolved status and a post-incident review template, and a per-model thumbs-up trend over a window of days. No incident types are defined, and nothing calls either module.

**Quotas** (`core/governance/quota.tk`): one global token limit, cost limit or both, per UTC day, ISO week, calendar month or all time, set with `loke quota set` and shown with `loke quota status`. `core/governance/spend_gate.tk` asks it before every send on the browser route, `loke ask`, `loke proxy` and no-custody dispatch; a refusal is audited as `quota_exceeded`, and a quota that cannot be read refuses. No quota set means unlimited. Each request reserves its estimated input and its longest possible reply (4,096 tokens in the browser, 2,048 for `loke ask` and `loke proxy`) before it is sent and is settled at what it used, so a long reply or several requests at once cannot pass the limit; a request that would only have fitted with a short reply is refused, and a token quota smaller than that reply refuses everything on that path. While a token quota is set, a local reply is limited to the same length. The input is an estimate, so a provider that counts more can pass the limit by the difference. Costs are list prices, not billed amounts. Local models cost nothing, but their tokens count. Not limited and not counted: moke's finance categorisation, which asks the local model directly, and the calls loke makes for itself (entity detection, intent classification, embeddings). A reply with usage but no text counts what the provider reported. Setting or removing the quota is audited (`quota_set`, `quota_removed`), in one transaction with the change.

**Scorecard** (`core/governance/scorecard.tk`, `core/governance/dashboard.tk`): a per-provider scorecard (requests, latency, error rate, cost) and a governance scorecard over a period (privacy coverage, local routing ratio, cost, open incidents, audit chain integrity), both derived from the audit trail. Compliance violations, a risk tier breakdown, ownership coverage, trend charts and drill-down are not built.

Neither scorecard is shown by any command or page. The compliance checks in `core/governance/compliance.tk`
report from the store (an empty trail fails, the chain is verified), and nothing runs them either (**GA5.7**).

---

### Agent Framework

**Agent Definition** (`core/agents/`): YAML/TOML format with name, schedule/trigger, model preference, risk level, permissions, max cost per run, owner. Auto-registered in governance use case registry.

**Scheduling & Triggers**: Cron schedules, file change triggers, webhook triggers, MCP event triggers. Manual via `loke agents run` or UI. Chained execution with circular dependency detection.

> **Nothing fires automatically.** `scheduler.tk` recognises three literal cron strings and ignores the current
> time. File-change, webhook and MCP-event triggers always answer "do not run". Nothing outside the tests calls
> the scheduler or the executor.

**Execution Sandbox**: Permission enforcement (file access restricted to declared paths), cost limit enforcement with pause-and-alert, configurable time limit (default 5 min). All governance controls apply.

**Templates**: Daily digest, code review assistant, expense categoriser, meeting prep, documentation updater, security scanner.

**Overnight Batch**: Low-power mode 11pm–7am (configurable), full resource allocation, morning digest.

---

### Memory Palace

**Palace Structure** (`core/memory/palace.tk`): Wings → Halls → Rooms → Closets (AAAK summaries) → Drawers (verbatim) → Tunnels (cross-links). Storage: SQLite + vector store.

**Search** (`core/memory/search.tk`): Keyword matching over a weighted index table. Scoped by wing/hall.

This is keyword prefix matching over `memory_index`, not semantic search, and its latency has not been measured.

**Automatic Context Enrichment**: Before every LLM call, search palace for relevant memories. Top-N included as AAAK context. Anonymised before cloud LLMs.

**Knowledge Graph** (`core/memory/graph.tk`): Entity extraction, relationship mapping, temporal validity windows, contradiction detection, graph visualisation.

**AAAK Shorthand** (`core/memory/aaak.tk`): Natural language → compressed shorthand. Readable by any LLM without decoder. Layered context loading (L0 → L3: deep memory via search).

No compression ratio is published, because none has been measured. The layer sizes are design budgets.

**Memory MCP Server** (`core/memory/mcp.tk`): Tools: `memory.search`, `memory.store`, `memory.facts`, `memory.context`, `memory.diary_write/read`, `memory.status`.

---

## Platform Layer

### HTTP Server

Port 11430. Localhost-only: the server binds to `127.0.0.1` by default (`[server] host` in `ooke.toml`), and `scripts/smoke_e2e.sh` asserts with lsof that the running listener is on `127.0.0.1` only (GA2.5). ooke native binary serving both API endpoints and UI pages.

**API Endpoints:**

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/health` | GET | System status (loke version, Ollama status, port) |
| `/api/models` | GET | Ollama model list |
| `/api/pipeline` | POST | Privacy pipeline + LLM inference |
| `/api/settings` | GET/POST | Configuration (API keys, port, preferences) |
| `/api/privacy` | GET/POST | Privacy filter status and controls |
| `/api/savings` | GET/POST | Token savings dashboard data: recorded requests, tokens, cost and disclosure. Savings are `null`, because none is measured |
| `/api/approve` | POST | Approval workflow |
| `/api/tabs` | GET/POST | Browser tab management |
| `/api/artifact` | GET/POST | Run a returned query specification locally over a dataset the caller holds |
| `/api/session` | GET/POST | Issue the session that bounds artifact queries |
| `/api/evaluate` | POST | Compare detection layers on a text or labelled file |
| `/api/layermetrics` | GET | Aggregated detection-layer metrics |
| `/api/privacylayers` | GET/POST | Read and set layer configuration |
| `/api/privacymodels` | GET/POST | Read and set registered models |

**Security**: CSP headers, HSTS, rate limiting, no stack traces leaked. CORS restricted to localhost origins.

**`/api/pipeline` has two modes.** A request that carries its dataset (headers and rows) is tried as a no-custody
dispatch first, to a local model only: the body is checked against the dataset's values and refused if it holds
one. Every other request must select the redact-and-forward path with `fallback_reason` and
`fallback_selected_by`.

### Extensibility

**Plugin Registration**: Via `plugin.registry.register(name, version, hooks)`. Privacy pipeline hooks (`privacy.before`, `privacy.after` — can append detections but cannot suppress built-in layers). Custom provider registration. Governance rule hooks (can only restrict, not relax).

### UI Platform

CSS custom properties design system (dark theme). Semantic HTML with responsive layout. Client-side routing, notification system, settings UI.

### Internationalisation

Translation function `t(key, params?)` with namespaced keys, interpolation, pluralisation. Locale files in JSON.

### Integration Framework

Adapter interface (connect/disconnect/health). OAuth 2.0 support with token refresh. HTTP client with timeout, retry, circuit breaker.

### Error Handling

Global catch with correlation ID logging. Consistent JSON error responses. Client-side toast notifications.

---

## Application Layer

### Browser Mode

ooke native binary with web view. Tab management, history, bookmarks. Chat interface with streaming responses. Dashboard persistence. Web privacy metadata (robots.txt AI directives).

### Terminal Mode (CLI)

**CLI Proxy** (`cli/src/proxy.tk`): Port 11431. HTTP proxy that filters, checks against policy, sends and records each request, then restores the reply. It refuses a foreign Origin or Host (403), an incomplete request (400), a body over 1 MiB (413), a client that stalls (408) and a request over the spending quota (429, with the reason), and serves four connections at once. Closing its terminal stops it; under `nohup` it stays.

> **A coding tool cannot use it yet (F3.9e).** Any tool name that is not a provider, including `claude-code`, routes
> to the local Ollama with that name as the model id. Replies are plain text, with status 200 for everything
> but those refusals, not the Anthropic Messages format. There is no streaming, block content is refused, and `system`, `model` and tools are dropped.

**Direct Prompting**: `loke ask <prompt>` with model selection (`--model`) and `--dry-run`. A request the browser would hold for approval is refused. Stdin is not read and replies are not streamed.

**Environment Integration**: `loke init`, shell profile setup, git hooks, VS Code config, `loke doctor` diagnostics.

**Placeholders.** `loke pipeline`, `queue list`, `queue cancel`, `memory search`, `agents list`, `overnight status` and
`models` print fixed text. "No jobs in queue" and "No agents registered" are not real results.

### MCP Framework

**MCP Server** (`mcp-toke/src/server.tk`): Port 11460. Tools: compress, decompress, template, analyse.

**MCP Broker** (`mcp-broker/src/server.tk`): Port 11436, POST only, four connections at once. A foreign Origin or Host is refused (403), and an incomplete or oversized request does not hold the others. Up to three stalled ones do not either; with all four busy, others wait for the timeout (about 10 s for a stalled client, 30 s for a hung upstream tool). Connects local MCP servers. Per-server permissions (tool allowlist/denylist, max-cost, require-approval). Privacy pipeline on all tool call data. A default server that starts after the broker is listed at the first `tools/list` at least ten seconds after its last probe.

**Limits.** There is no audit trail on every invocation: the broker records refusals, not forwarded calls
(**F3b.19**). An outbound privacy failure stops the call; an inbound restore failure passes the reply on with a
warning. No loke process serves the memory MCP tools yet.

### Desktop Distribution

DMG (macOS), NSIS (Windows). Code signing and notarisation. Auto-update via GitHub Releases. Portable CLI binary.

---

## Build & Test

**Build**: `./scripts/build_loke.sh` builds the server; `./scripts/build_trees.sh <loke-cli|moke>` builds the others.
Both refuse a toolchain that does not match `TOOLCHAIN.lock`.

**Tests**: `./scripts/run_tests.sh` compiles and runs every `test_*.tk` file. `./scripts/quality-gate.sh` adds the
static checks and the end-to-end smokes over the built binaries. What the tests exercise is in
[test-coverage.md](test-coverage.md).

**CI**: GitHub Actions workflow — builds toke/ooke from source, runs tests, produces structured JSON artefact.

---

## Deployment

- **Single native binary**: No external runtime dependencies
- **Ollama**: Local models via REST API (installed separately)
- **Presidio**: Optional Python sidecar for enterprise PII detection
- **LLMLingua**: Optional Python sidecar for prompt compression
- **Privacy Filter**: Optional Python sidecar (OpenAI model, port 11435)
- **No data leaves device during local inference**
- **Cloud routing**: Explicit user opt-in with per-request confirmation available

---

## Compliance Configurations

| Regulation | Consensus | Layers | Thresholds | Key Entity Types |
|-----------|-----------|--------|-----------|-----------------|
| GDPR | most-restrictive | All enabled | 0.6–0.7 | EMAIL, PHONE, PERSON, ADDRESS, DOB, IBAN, NATIONAL_ID |
| HIPAA | most-restrictive | All + Presidio | 0.6 | PERSON, DOB, MEDICAL_RECORD, SSN, PHONE, EMAIL, DEVICE_ID |
| AU Privacy Act | most-restrictive | Regex + NER | 0.7 | PERSON, TFN, MEDICARE, PHONE, EMAIL, ADDRESS, DRIVERS_LICENCE |

> **These are preset definitions loke ships, not enforced configurations, and they do not make a deployment
> compliant with any regulation.** Nothing applies them to a request. The consensus strategies are implemented and
> can be set in `config.toml`; the thresholds in this table are not read by any code.

---

## Performance Targets

> **These are design targets, and not one has been measured.** Do not quote any row as a result. See
> [metrics-baseline.md](metrics-baseline.md#withdrawn-figures).

| Metric | Target | Measured |
|--------|--------|----------|
| Pipeline overhead (anonymise + compress + route) | < 1 second | never |
| Intent classification | < 10ms | never |
| First response token streaming | < 2 seconds after pipeline | never |
| UI interactions | < 100ms | never |
| Memory search (100K drawers) | < 500ms | never |
