# CB1 — correctness benchmark harness

The harness for `docs/specifications/correctness-benchmark.md` (epic CB1): three arms, A (data in
the prompt), B (schema only, direct answer) and C (schema only, artifact executed locally), scored on
identical items and compared paired.

**Nothing here has been run against a model, and no figure exists.** The self-tests run on synthetic
items in `fixtures/` (not DABench items) with a scripted fake model and a fake executor.

| Module | Story | What it does |
|---|---|---|
| `items.py` | CB1.2 | Reads items in DABench's layout, refuses rather than drops a malformed item, SHA-256 per file and a snapshot digest, a required licence record |
| `scoring.py` | CB1.2 | `@name[value]` extraction and matching; an item is correct only when every sub-question is |
| `gold.py` | CB1.2 | Gold-executability check before any arm runs (X1–X4), with the harness sandbox for gold programs |
| `harness.py` | CB1.2 | Runs the arms through one model callable; sentinel check on every B/C dispatch; re-ask/retry budget; void conditions Z1, Z4, Z5, Z6; coverage (K4, K5); the paired comparisons table |
| `reformat.py` | CB1.2a | The output contract: stage 1 (deterministic, model-free; identity for A and B, one fixed plain-text template for C), stage 2 (one reformat model, SHA-256 digest of model, prompt and decoding, applied to every output with no bypass, arm-blind, recorded verbatim), both conditions scored, reformat delta and format compliance per arm, the 5 pp symmetry gate, result-sink rows |
| `audit.py` | CB1.4 | Stratified ~100-item audit sample from a recorded seed, drawn and digested before results (F3); per-item verdicts; paired comparisons on the raw set and the audited subset, each with N; absolute figures only with the cancellation argument |
| `tokens.py` | CB1.5 | Tokens per completed task per arm against arm A, every dispatch counted (re-asks, retries, returned results), DA1.1 `tokens_source`, a named tokeniser, cost lines naming model, version and price date |
| `stats.py` | CB1.2 | Exact McNemar, Newcombe paired interval, Wilson, minimum detectable difference at 80% power, Benjamini–Hochberg |

```sh
python3 -m unittest discover -s benchmarks/cb1 -t .    # the quality gate runs this
```

## What a real run still needs

- The DABench files (Apache-2.0) placed locally and loaded with `items.load(..., Licence("InfiAgent-DABench", "Apache-2.0", "arXiv:2401.05507"))`.
- A `model` callable for the pinned frontier model. That is a paid provider call, and every
  dispatch still goes through loke's privacy path; none is wired here.
- `profile` bound to loke's NC1.2 profile emitter and `executor` bound to loke's production artifact
  executor (E4). Both are toke code, so a real run needs a bridge to them; the harness only takes them
  as parameters.

## Sandbox

`gold.py`'s sandbox runs the benchmark's own gold programs only: a child Python in isolated mode, in a
throwaway directory with a copy of one table, an empty environment apart from PATH and HOME, a CPU
limit and a timeout. It does not cut the network. It is the harness's, not loke's (spec 4.4, S1–S4),
and no result from it says anything about executing model-generated code.
