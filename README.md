# loke

[![CI](https://github.com/karwalski/loke/actions/workflows/ci.yml/badge.svg)](https://github.com/karwalski/loke/actions/workflows/ci.yml)

loke runs on your machine, between your tools and external language models. Traffic you route through
it is inspected, minimised and logged before it leaves.

loke is pre-release software (0.4.0, macOS). This page says what works today and what does not.
Every capability statement is tracked in the [claims register](docs/claims.md) with the code and test
behind it, and figures are published only in [the metrics baseline](docs/metrics-baseline.md).

- [How it works](#how-it-works)
- [What works today](#what-works-today)
- [Limits](#limits)
- [Quick start](#quick-start)
- [Features](#features)
- [moke, the demo application](#moke-the-demo-application)
- [Project structure](#project-structure)
- [Documentation](#documentation)

## How it works

There are two paths. Which one a request takes is recorded.

```
NO CUSTODY (intended primary path)        REDACT AND FORWARD (fallback)

Question + local data                     Prompt
    |                                         |
    v                                         v
Schema profile                            Privacy filter
(names, types, cardinality; no rows)      (regex, NER, Presidio, sidecar)
    |                                         |
    v                                         v
Model                                     Token optimiser -> router -> model
    |                                         |
    v                                         v
Query specification                       Response, placeholders restored
    |                                         |
    v                                         v
Runs locally over your data               Reply
```

**No custody** sends the shape of the data and the question. The model returns a specification that
runs locally. This is standard practice in text-to-SQL and loke does not claim it is new. loke treats
it as a security control: the outgoing body is checked against the dataset's values, each dispatch is
recorded, and what a session can extract is bounded.

**Redact and forward** replaces detected identifiers with placeholders, sends the text, and restores the
values in the reply. It carries most requests today. Redaction reduces disclosure; it does not prevent
identification, because models can infer people and organisations from context.

If no detection layer completes a scan, loke refuses the request instead of forwarding it.

## What works today

| Area | State |
|---|---|
| Browser mode (`/api/pipeline`) | Filter, kill switch, organisation policy, approval hold, optimiser, router and audit all run on the request path |
| `loke ask` | Runs the same filter, policy, router and audit. No streaming, no stdin |
| `loke proxy` | Filters and records each request, but is **not yet usable by a coding tool**: it answers plain text, not the Anthropic Messages format, and `claude-code` routes to the local Ollama ([F3.9e](docs/epics-and-stories.md)) |
| No-custody dispatch | Built for requests that attach a dataset, to a local model only. Running a returned specification is a separate call that no page makes yet |
| MCP broker | Permissions and filtering work. Forwarded calls are not audited |
| Memory palace | Library and tests; search is keyword matching |
| Agents | Library and tests. Nothing starts an agent: there is no cron parser and no event source |
| Distributed inference, MLX | Not wired in |

## Limits

- **loke sees only what is routed through it.** It has no certificate authority, proxy auto-configuration
  or packet filter. The [bypass corpus](docs/specifications/enforcement-bypass-corpus.md) lists the ways
  around it.
- **A schema can itself be sensitive.** No-custody disclosure is bounded and auditable, not zero, and a
  returned query is a channel that can leak values over several turns.
- **Database encryption** is **not** currently active. The toolchain links plain SQLite, so the database is
  plaintext on disk; use full-disk encryption. API keys are in the macOS Keychain.
- **The audit chain is unkeyed.** It detects edits, but someone who can write the file can recompute it.
- **Spending is unlimited until you set a quota** (`loke quota set`), checked before each send on estimated input plus the longest possible reply, at list prices.
- **Presets are not compliance.** They do not make a deployment compliant with any regulation.
- **No Apple Silicon performance claim has been tested on target hardware.**

## Quick start

You need macOS, [Ollama](https://ollama.com), and the toke and ooke versions pinned in
[`TOOLCHAIN.lock`](TOOLCHAIN.lock). The build refuses any other version.

```bash
export TOKE_DIR=/path/to/toke OOKE_DIR=/path/to/ooke

./scripts/build_loke.sh                  # loke server
./scripts/build_trees.sh loke-cli        # command line
./scripts/build_trees.sh moke            # demo application

(cd packages/browser && ./build/loke) &              # http://127.0.0.1:11430
(cd packages/moke && ../../build/trees/moke/moke) &  # http://127.0.0.1:11432

./build/trees/loke-cli/loke-cli doctor               # check the setup
./build/trees/loke-cli/loke-cli ask "your question"
```

Tests and checks:

```bash
./scripts/run_tests.sh       # test suite
./scripts/quality-gate.sh    # everything CI runs, plus the end-to-end smokes
```

## Features

Details and module names are in [docs/features-loke.md](docs/features-loke.md).

### Privacy & anonymisation

Layered PII detection, reversible placeholders and guardian prompt injection. Routing a prompt through
the filter before it leaves is a contributor invariant enforced by review, not a property of the host.

- **Regex detector** — 22 patterns (email, AU and US phone, credit card, TFN, ABN, SSN, IPv4, URL,
  API key, Medicare, BSB, bank account, CRN, passport, driver licence, super member number, and UK and
  Singapore identifiers). Ambiguous number formats match only after the words that name them
- **Local NER** — SLM-based entity recognition via Ollama
- **Presidio** — 180+ entity types via optional Python sidecar
- **Privacy Filter sidecar** — OpenAI Privacy Filter model (1.5B params), off by default
- **OS keychain** — API keys stored in macOS Keychain; a key found in `settings.json` is moved there on first read
- **Log redaction** — all log output auto-redacted for PII before writing

Layers, thresholds, routing by entity type and consensus are set in `config.toml`:
[docs/privacy-filters.md](docs/privacy-filters.md).

### Token optimisation

No token saving is published, because none has been measured.

- **TOON format** — a token-efficient serialisation for structured data
- **LLMLingua compression** — client implemented; requires a sidecar service this repository does not bundle
- **Semantic caching** — real vector-similarity lookup at a 0.92 threshold; needs a local embedding model
- **Local routing** — a task handled on-device costs nothing in API tokens

### Routing

A keyword classifier picks the task type. The router then chooses among the models that the sensitivity
rules permit, with three inference tiers: Interactive, Considered, Background. Four strategies are
available: cheapest-adequate, fastest, best-quality and local-first.

### Governance

- Kill switch (global/per-provider/per-use-case/per-agent), checked before each model call
- Risk classification, and graduated warnings (info/advisory/caution/block)
- An append-only interaction ledger with a hash chain for tamper detection; check it with `loke audit verify`
- A disclosure record for each request sent, reserved before the send
- Regulatory policy presets (GDPR, HIPAA, AU Privacy Act, CCPA, APRA CPS 230 and 234). They are definitions
  and are not applied to requests
- Usage reports with `loke report generate`

### Agents and memory

Agent definitions with capability-scoped execution: path, tool and cost limits. Overnight batch processing
is modelled but not scheduled. The memory palace has a knowledge graph with relationship mapping, AAAK
shorthand, and a memory MCP server (`memory.search`, `memory.store`) that no loke process serves yet.

### MCP

A toke MCP server, and a broker with per-server permissions (tool allowlist/denylist, max-cost,
require-approval) and the privacy pipeline on all tool call data. There is no audit trail on every
invocation: refusals are recorded, forwarded calls are not.

### Command line

| Command | Purpose |
|---|---|
| `loke doctor` | Check Ollama, sidecars and configuration |
| `loke ask "<prompt>"` | Send one prompt through the pipeline (`--model`, `--dry-run`) |
| `loke proxy <tool>` | Filters prompts sent to port 11431 and forwards them to a model; see [What works today](#what-works-today) |
| `loke kill-switch on\|off\|status` | Stop or resume external calls |
| `loke audit verify` | Check the audit chain |
| `loke report generate` | Usage report for a period |
| `loke privacy evaluate` | Compare detection layers on a text or labelled file |
| `loke privacy add-model` | Register a token classifier as a layer |
| `loke benchmark <model>` | Score a local model |
| `loke companion exo status` | Show an Exo cluster's state |
| `loke erase --everything` | Delete all local loke data (needs `--yes`) |

`loke pipeline`, `queue`, `memory`, `agents` and `overnight` are placeholders that print fixed text.

## moke, the demo application

moke is a data analysis app that sends its requests through loke. It shows the pre-send privacy review,
sensitivity badges, the kill switch, per-reply token counts and cost as loke reports them, and the
optimiser's measured bytes. Its Insight Lab runs K-Means, Z-Score, IQR and Pearson correlation in the
browser with zero data egress.

It ships 16 datasets: 15 synthetic and 1 real. The real one is the BITRE Australian Road Deaths Database
(CC BY 3.0 AU). The synthetic ones imitate Australian public-sector and enterprise data; **their names and
identifiers are fabricated and they are not government data**.

Details: [docs/features-moke.md](docs/features-moke.md).

## Project structure

```
packages/
├── core/            # Privacy, router, optimiser, cache, storage, audit, governance, agents, memory
├── browser/         # loke server and browser mode
├── cli/             # Command line and proxy
├── mcp-broker/      # MCP broker
├── mcp-toke/        # toke MCP server
├── moke/            # Demo application
├── privacy-filter/  # Optional Python sidecar
└── shared/          # Types, configuration, logging
src/                 # Legacy tree, type-checked but not shipped (F10.12)
tests/               # Unit and integration tests
benchmarks/          # Measurement harnesses and evidence ledger
docs/                # See below
scripts/             # Build, test and check scripts
```

loke is written in [toke](https://tokelang.dev) on the [ooke](https://github.com/karwalski/ooke) framework
and compiles to native binaries. Local models run through Ollama (REST).

## Documentation

| Document | Contents |
|---|---|
| [Architecture](docs/architecture.md) | Layers, modes and data flow |
| [Design principles](docs/design-principles.md) | Why loke behaves as it does |
| [Threat model](docs/threat-model.md) | What loke defends against |
| [Privacy filters](docs/privacy-filters.md) | Configuring detection layers |
| [loke features](docs/features-loke.md) and [moke features](docs/features-moke.md) | Feature reference |
| [Claims register](docs/claims.md) | Each public claim, its code and its test |
| [Metrics baseline](docs/metrics-baseline.md) | The only source of published figures |
| [Test coverage](docs/test-coverage.md) | What the tests exercise |
| [Epics and stories](docs/epics-and-stories.md) | The backlog |

See [CONTRIBUTING.md](CONTRIBUTING.md) to contribute and [SECURITY.md](SECURITY.md) to report a
vulnerability.

## Licence

Apache License 2.0; see [LICENSE](LICENSE). Exo (GPL-3.0), planned for distributed inference, is only ever
reached as a separate process over its network API and is never linked into loke.
