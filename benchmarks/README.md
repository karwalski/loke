# Benchmarks

Measurement harnesses and their recorded results.

**Nothing here has been run yet.** The apparatus is being built first, deliberately, because until a
measurement can be recorded reproducibly there is no point taking one — it will be quoted and it will
not be traceable. `docs/metrics-baseline.md` is the only place figures are published, and its measured
column is currently empty. That is the honest state.

## Why this directory exists rather than tests

toke's `std.test` exposes three assertion functions over string comparison. A test can therefore assert
that a value cleared a threshold, but it cannot record the value. Every figure this project has ever
quoted was written by hand into prose. This directory is the fix: harnesses write numbers, with
provenance, to `results/`.

## The contract

`lib/result.py` refuses to record a measurement that could not be reproduced or interpreted. It
rejects, rather than warns:

| Missing | Why it is fatal |
|---|---|
| `units` | A bare number is uninterpretable |
| `workload` | A figure without its workload is not a measurement |
| `n` | Sample size determines whether the number means anything |
| `tokenizer` on a token-denominated metric | Token counts differ by tokenizer; `"bytes"` is an acceptable explicit answer, silence is not |
| `model_version` when `model` is set | Model behaviour changes between versions |
| An interval, when more than one run was recorded | A repeated measurement must report its spread |
| A BCa interval, when more than one run was recorded | The methodology specifies BCa (VM1.3) |
| Two or more runs, for anything with a model or a clock | One run of a varying quantity is not a result (VM1.3) |

Filled automatically: the toke and ooke commits from `TOOLCHAIN.lock`, the loke commit, the container
identity if running in one, the host platform, and the timestamp.

A `caveat` field exists because the caveat has to travel with the number wherever it is quoted. Use it.

## Reproducibility

`Dockerfile` at the repository root builds a pinned environment from `TOOLCHAIN.lock`. Results recorded
inside it carry the container identity.

Results measured on linux/amd64 are **not** comparable with results measured on Apple Silicon. Anything
concerning local inference must state which it was — see epic LC1 for what a non-Apple-Silicon
environment cannot validate at all.

## Running

```sh
python3 -m benchmarks.lib.result     # self-test the guards
python3 -m unittest benchmarks.lib.test_result   # BCa against scipy, repetition rule
docker build -t loke-bench .         # pinned environment
```

## Layout

```
benchmarks/
  lib/result.py     numeric result sink and its guards (VM1.1)
  results/          recorded measurements, JSON Lines, git-ignored
  cb1/              correctness-benchmark harness, three arms, paired statistics (CB1.2-CB1.5); no model run yet
  toon/             serialisation baselines — B1/B2/B3 measured with real tokenisers (VM1.7)
```

`toon/` is specified in full in `docs/research/toon-benchmark-methodology.md`, which is already at
publishable standard: named baselines, twelve task types, four data shapes, a licensed dataset table,
N with warm-up discard, bootstrap intervals, Wilcoxon signed-rank, multiple-comparison correction and
checksummed snapshots. It does not need redesigning.

The **baseline half is implemented and measured** — see [`toon/README.md`](toon/README.md). It counts
input tokens for indented JSON, minified JSON and YAML with real provider tokenisers, offline, and
records through `lib/result.py`. The accuracy half needs an LLM-as-judge and repeated frontier-model
calls across every configuration, which is recurring spend nobody has budgeted, so it is unstarted
rather than half-started.

Worth knowing before quoting anything about tokens: **deleting whitespace alone is worth 1.35x to
1.80x**. Any compression claim has to beat minified JSON, not pretty-printed JSON.

## Interval method

VM1.3. `bca_ci` is the bias-corrected and accelerated (BCa) bootstrap interval of the mean that the
methodology specifies, and `summarise()` attaches it after discarding the warm-up run. Up to seven
kept runs the bootstrap distribution is enumerated exactly (all n^n resamples, grouped by multiset),
so no seed is involved; past seven, 10 000 seeded resamples. The label says which
(`bca-bootstrap-exhaustive-3125`, `bca-bootstrap-10000-seed0`). When every run gave the same value
BCa is undefined and the interval is that point, labelled `bca-bootstrap-degenerate-identical-runs`.

`test_result.py` (run by the quality gate) holds it to `scipy.stats.bootstrap(method='BCa')`, handed
the same bootstrap distribution, both live where scipy is installed and through values frozen from
scipy 1.17.1. The percentile bootstrap it replaces is gone, and `validate` refuses a repeated
measurement whose interval is not BCa.

**Repetition is enforced.** A measurement that can differ between runs (anything with a `model`, and
anything timed: units such as `ms` or `MB/s`, or a latency/throughput metric) is refused unless it
records at least two kept runs and their interval. A figure computed exactly from fixed inputs (a
token count, recall over the committed corpus) is recorded once, because repeating it cannot change
it. The toke sink (`core.eval.resultsink`) makes the same refusals, and `loke benchmark` runs its case
set five times by default (`--runs 3` to `--runs 8`), discards the first, and records each figure with
the BCa interval from `core.eval.interval`, which enumerates the same distribution.
