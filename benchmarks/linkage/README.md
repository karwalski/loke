# Scoping ablation for cross-prompt linkage — harness only

**Story:** PL1.4
**Design:** [`docs/research/disclosure-measurement-findings.md`](../../docs/research/disclosure-measurement-findings.md) §6
**Workload:** `linkage-scoping-ablation-v1`

```
python3 -m unittest benchmarks.linkage.test_run   # the gate runs these
python3 benchmarks/linkage/run.py                 # the fake attacker's table, about 1 s
```

**No result is published from this directory, and none can be recorded.** The findings require an
LLM attacker, pre-registered with its prompt and reported per model (Ko et al. move linkage by
20–40 pp with the attacker model). Only `ClassicalMatcher`, a deterministic test fake, exists;
`--record` refuses it, and `PreregisteredLLMAttacker` is an interface that raises until a model run is
authorised.

What is built: a synthetic corpus (200 entities, each in 5 prompts, across sessions, the task fixed);
arms A (persistent global), B (per-session), C (per-request) and D (no substitution) crossed with
`opaque_token` and `type_consistent` surrogates; E, the random re-pairing control, taken within each
cell; and scoring as `LSR(arm) − LSR(E)` with Wilson intervals on each rate, a bootstrap interval on the
difference, and TPR at 1% and 0.1% FPR with the positive and negative counts stated (spec §7.4 P4).

Arms B and C are simulated policies: PL1.3 has not decided or built loke's scoping, and loke's
placeholders today are per-request ordinals. The fake's table already shows why arm E is mandatory:
per-request opaque tokens are all `[PERSON_1]`, so the raw linkage rate is near 1 and the
control-corrected advantage is near 0.
