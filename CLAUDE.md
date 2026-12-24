# loke — Claude Code Context

## Project Overview

loke is a locally-run intelligence layer between users and external LLMs. It intercepts, anonymises, optimises, and routes LLM traffic. The mission is to keep people "between the lines" — regulatory, organisational, cost, and ethical.

## Tech Stack

- **Language:** toke (compiles to native binary via ooke)
- **Framework:** ooke ([github.com/karwalski/ooke](https://github.com/karwalski/ooke)) — lightweight CMS and web application framework, compiles to a single native binary with no external runtime dependencies
- **Build:** `scripts/build_loke.sh` and `scripts/build_trees.sh`, at the versions pinned in `TOOLCHAIN.lock`
- **App Shell:** ooke native binary with web view (browser mode) — replaces Electron
- **Platform:** macOS first, Windows planned
- **License:** Apache 2.0

## Project Structure

```
packages/
├── core/              # Shared engine: privacy, router, optimiser, cache, storage, audit,
│                      #   governance, agents, memory
├── browser/           # loke server and browser mode (port 11430)
├── cli/               # Command line and proxy (port 11431)
├── moke/              # Demo application (port 11432)
├── mcp-toke/          # toke MCP server
├── mcp-broker/        # MCP broker
├── privacy-filter/    # Optional Python sidecar
└── shared/            # Shared types, configuration, logging
src/                   # Legacy tree: type-checked, not shipped (F10.12)
```

## Key Commands

```bash
export TOKE_DIR=... OOKE_DIR=...          # checkouts at the TOOLCHAIN.lock pins
scripts/build_loke.sh                     # server
scripts/build_trees.sh <loke-cli|moke>    # command line, demo
scripts/run_tests.sh                      # test suite
scripts/quality-gate.sh                   # full gate; --step checks for static checks only
```

## Code Conventions

- Files/dirs: `kebab-case`
- British English in user-facing strings (anonymise, optimise)
- Conventional commits: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`
- No GPL dependencies in core (Exo is a separate process via REST API)
- Every code path in this repository that reaches an external provider must traverse the privacy filter. This is a contributor invariant enforced by review, not a property of the language or the machine

## Architecture

The core engine (privacy, router, optimiser, MCP) is mode-agnostic — shared between browser mode and CLI mode. Implemented in toke, hosted on ooke.

Two data paths, and the distinction matters when writing code:

1. **No-custody (intended primary, epic NC1, partly built):** schema profile + intent out → the model returns an executable artifact → loke validates it and executes it locally against data that never leaves the device. Dispatch and local execution exist; no page yet runs a returned artifact.
2. **Redact and forward (carries most requests today):** privacy filter → token optimiser → router → provider → response restoration.

Path 2 is a fallback, not the destination. Do not describe it as loke's architecture in user-facing
text, and do not present the no-custody flow as novel — it is standard practice in text-to-SQL and
ships in several commercial products. loke's contribution is treating it as a security control with a
threat model, artifact validation and an audit obligation. See `docs/research/disclosure-measurement-findings.md`.

External integrations (Ollama, Presidio, LLMLingua, RouteLLM) are all called via REST and remain language-agnostic.

## Important Constraints

- Privacy is the product — any data leak is P0
- **Figures:** `docs/metrics-baseline.md` is the only place this project publishes numbers from, and it
  has precedence over every other page. Do not restate a figure from elsewhere; cite that file. Do not
  add a figure without a measurement behind it
- **Claims:** before writing any capability claim, check it against `docs/claims.md` and the nine
  things the project must not claim in `docs/research/disclosure-measurement-findings.md` §8
- Never add a code path that reaches an external provider without traversing the privacy filter. Never make the filter fail open — if no detection layer is healthy, fail the request
- Never log PII, even at debug level
- Local-first: system must function with no network
- Feedback (thumbs up/down) is a first-class feature on every interaction
- Warnings must be earned — don't cry wolf
- The user is the authority — loke advises, user decides

## Key Documents

- `docs/design-principles.md` — Human-centred design principles
- `docs/epics-and-stories.md` — Full epic and story breakdown; finished stories link to `docs/archive/story-evidence/`
- `docs/architecture.md` — Layered architecture, runtime modes, pipeline data flow
- `CONTRIBUTING.md` — Development setup and coding standards
