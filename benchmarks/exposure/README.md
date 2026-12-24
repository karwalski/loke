# Exposure metric validation, step 1: dose-response

**Story:** EM1.2 (step 1 of 4)
**Specification:** [`docs/specifications/exposure-metric.md`](../../docs/specifications/exposure-metric.md) §7.1
**Workload:** `exposure-dose-response-v1`, frozen in `preregistration.json` (digest in `preregistration.sha256`; the run refuses an edited design, V1)

```
python3 benchmarks/exposure/run.py --self-test   # guards on the instrument (the gate runs these)
python3 -m unittest benchmarks.exposure.test_run
python3 benchmarks/exposure/run.py               # the sweep, about 15 s
python3 benchmarks/exposure/run.py --seeds 5     # and whether each verdict holds on 5 seeds
python3 benchmarks/exposure/run.py --record      # write through benchmarks/lib/result.py
```

## What it does

Injects disclosure of known magnitude into a synthetic payload, five dose levels per component
including zero (D1, D2), the task held fixed (D4), and runs Anonymeter's three classical attacks
(singling out, linkability, inference) against it. Each axis is Anonymeter's control-corrected risk,
`R = (r_train − r_control) / (1 − r_control)` with Wilson-centre rates, as read from the paper
(spec §2.2), plus the naive-attack validity check. Monotonicity is reported per component and axis
(D3), with the expected axes from the spec's §4 table.

| Component | Dose | Expected axes |
|---|---|---|
| `qi_fields` | quasi-identifier fields present, 0–4 | S, L |
| `entities` | quarters of the cohort disclosed as rows, 0–4 | S, I |
| `real_values` | of four present QI fields, how many are real (the rest type-consistent surrogates), 0–4 | S, L, I (a gate, §4.1: reported, never summed) |
| `distributional` | QI fields the secret's cross-tab is broken down by, 0–4, no rows | S, I |

## What it does not do

- Steps 2–4 (§7.2–7.4): correlation across 30–50 configurations, two structurally different attacks
  and TPR at low FPR, all against attacker models pre-registered per model. That is model spend.
- Measure loke. The payloads are built here, not taken from loke's disclosure records (EM1.3).
- The field/schema-name component, whose threat is structural and needs a schema-reconstruction
  attack none of the three here is.
- Repeat runs with a BCa interval (V4). A pure simulation has no warm-up or run-to-run noise beyond
  the seed; `--seeds K` reports whether each verdict holds across seeds instead.
