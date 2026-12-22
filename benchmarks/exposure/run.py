#!/usr/bin/env python3
# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Exposure metric validation, step 1: dose-response on injected disclosure (story EM1.2).

What this is
------------
docs/specifications/exposure-metric.md §7.1. Synthetic datasets carry a disclosure whose
magnitude is known by construction (D1), at five levels per component including zero (D2),
with the task held fixed so the dose is the only thing that varies (D4). Three classical
attacks, Anonymeter's three (singling out, linkability, inference), are run against each
disclosure, and each axis is reported as Anonymeter's control-corrected risk (Eq. 3, see
benchmarks/lib/attack_stats.py) with its intervals. Monotonicity is reported, not assumed
(D3): a component that does not move its own axes with its own dose has failed.

What it is NOT
--------------
- Not steps 2-4 (§7.2-7.4). Those need attacker LLMs pre-registered per model across 30-50
  configurations, which is model spend nobody has authorised. Nothing here correlates
  anything with anything; it shows only whether each axis responds to its dose.
- Not a measurement of loke. The disclosures are synthetic payloads built here, not records
  of requests loke sent. The figure says the AXES respond to the components; whether loke's
  disclosure records score low on them is EM1.3.
- No model is called. Every attack is a classical matcher.

The setting, in Anonymeter's terms
----------------------------------
A user's dataset D_train (the records a disclosure was made from) and an independent
D_control drawn from the same population. The disclosure (the "payload") is built from
D_train at the dose under test. The MAIN attack targets D_train records, the CONTROL attack
runs the same algorithm on D_control records, and the NAIVE attack guesses at random from
the attribute domains (Anonymeter's validity baseline, Eq. 2). Equal sizes for D_train and
D_control, so Anonymeter's Appendix B rescaling for singling out is not needed.

Usage
-----
    python3 benchmarks/exposure/run.py               # measure and print
    python3 benchmarks/exposure/run.py --record      # also write through benchmarks/lib/result.py
    python3 benchmarks/exposure/run.py --self-test   # guards on the instrument
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import pathlib
import random
import sys
from collections import Counter, defaultdict

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO))

from benchmarks.lib import attack_stats as st  # noqa: E402
from benchmarks.lib import result as result_sink  # noqa: E402

PREREG = HERE / "preregistration.json"
PREREG_PIN = HERE / "preregistration.sha256"
WORKLOAD = "exposure-dose-response-v1"

CAVEAT = (
    "Synthetic data, classical attackers, no model called. Step 1 of four (exposure-metric.md "
    "§7.1): it shows whether an axis responds to an injected dose, not that it correlates with "
    "attack success on real disclosures (steps 2-4, unrun). Not a measurement of loke's own "
    "requests. Risk is Anonymeter Eq. 3; its interval is a departure (the paper gives none).")


# ── pre-registration (V1) ─────────────────────────────────────────────────────────────────

def load_prereg() -> dict:
    """The frozen design. Refuses to run if it moved from its recorded digest (V1)."""
    raw = PREREG.read_bytes()
    want = PREREG_PIN.read_text().split()[0] if PREREG_PIN.exists() else None
    got = hashlib.sha256(raw).hexdigest()
    if want != got:
        raise SystemExit(
            f"preregistration.json digest {got[:12]} does not match the recorded "
            f"{(want or 'none')[:12]}. The design is frozen before measurement (V1); a "
            "change is a new pre-registration with a new workload name, not an edit.")
    return json.loads(raw)


# ── the synthetic population ──────────────────────────────────────────────────────────────

QI = ("zip", "gender", "birth_year", "occupation")


def domains(p: dict) -> dict[str, list]:
    d = p["population"]
    return {
        "zip": [f"{3000 + i:04d}" for i in range(d["zips"])],
        "gender": ["F", "M"],
        "birth_year": list(range(1940, 1940 + d["birth_years"])),
        "occupation": [f"occ{i:02d}" for i in range(d["occupations"])],
        "secret": [f"dx{i}" for i in range(d["secrets"])],
    }


def make_records(rng: random.Random, n: int, dom: dict, p: dict) -> list[dict]:
    """Records whose secret is partly predictable from occupation: generic inference the
    control attack must absorb, so the control is not trivially zero."""
    corr = p["population"]["secret_occupation_correlation"]
    sec = dom["secret"]
    out = []
    for _ in range(n):
        r = {q: rng.choice(dom[q]) for q in QI}
        if rng.random() < corr:
            r["secret"] = sec[dom["occupation"].index(r["occupation"]) % len(sec)]
        else:
            r["secret"] = rng.choice(sec)
        out.append(r)
    return out


# ── the disclosure, at a dose ─────────────────────────────────────────────────────────────

def build_payload(rng: random.Random, train: list[dict], component: str, dose: int,
                  dom: dict, p: dict) -> dict:
    """The disclosed payload for one (component, dose). Other components sit at baseline.

    Returns {"rows": [...], "cols": [...], "agg": {...} | None, "agg_cols": [...]}. The task
    (§7.1 D4) is fixed: the same analysis request, so only the disclosure varies.
    """
    targets = train[: p["targets"]]
    if component == "qi_fields":
        cols = list(QI[:dose])
        rows = [{c: t[c] for c in cols} | {"secret": t["secret"]} for t in targets]
        return {"rows": rows, "cols": cols, "agg": None, "agg_cols": []}
    if component == "entities":
        k = round(len(targets) * dose / 4)
        rows = [{c: t[c] for c in QI} | {"secret": t["secret"]} for t in targets[:k]]
        return {"rows": rows, "cols": list(QI), "agg": None, "agg_cols": []}
    if component == "real_values":
        # Every QI column is present; `dose` of them carry the real value and the rest a
        # type-consistent surrogate (a value from the same domain, fixed per record).
        real = set(QI[:dose])
        rows = []
        for t in targets:
            row = {c: (t[c] if c in real else rng.choice(dom[c])) for c in QI}
            row["secret"] = t["secret"]
            rows.append(row)
        return {"rows": rows, "cols": list(QI), "agg": None, "agg_cols": []}
    if component == "distributional":
        # No row-level data at all: a cross-tab of the secret by the first `dose` QI fields,
        # computed over D_train. Dose 0 is the overall distribution only.
        agg_cols = list(QI[:dose])
        agg: dict[tuple, Counter] = defaultdict(Counter)
        for t in train:
            agg[tuple(t[c] for c in agg_cols)][t["secret"]] += 1
        return {"rows": [], "cols": [], "agg": dict(agg), "agg_cols": agg_cols}
    raise KeyError(component)


def payload_bytes(pl: dict) -> int:
    """Bytes of the payload as JSON: the strawman baseline (§4.2), reported, never an axis."""
    agg = None if pl["agg"] is None else {"|".join(map(str, k)): dict(v) for k, v in pl["agg"].items()}
    return len(json.dumps({"rows": pl["rows"], "agg": agg}, sort_keys=True,
                          separators=(",", ":")).encode())


# ── the three attacks ─────────────────────────────────────────────────────────────────────

def _match(rec: dict, pred: dict) -> bool:
    return all(rec[c] == v for c, v in pred.items())


def _nearest(rng: random.Random, rows: list[dict], query: dict, cols: list[str]) -> int | None:
    """Index of the payload row agreeing with `query` on the most of `cols`; ties broken
    at random (seeded), so a column-free match is a uniform guess, not row 0."""
    if not rows:
        return None
    best, idx = -1, []
    for i, r in enumerate(rows):
        s = sum(1 for c in cols if r.get(c) == query[c])
        if s > best:
            best, idx = s, [i]
        elif s == best:
            idx.append(i)
    return rng.choice(idx)


def singling_out(rng, pl, train, control, dom, na) -> tuple[list[bool], list[bool], list[bool]]:
    """Anonymeter §5.1: a guess is a predicate; it succeeds if exactly one record matches.

    Predicates come from the payload: each row's disclosed QI values, or an aggregate cell
    of count 1. The same predicates are evaluated on D_train (main) and D_control (control).
    Guesses beyond what the payload supports are naive (random domain values), so every
    attack makes exactly `na` guesses at every dose.
    """
    def naive_pred():
        c = rng.choice(QI)
        return {c: rng.choice(dom[c])}

    preds = []
    if pl["rows"]:
        for row in pl["rows"]:
            preds.append({c: row[c] for c in pl["cols"]} or naive_pred())
    elif pl["agg"] is not None:
        for key, cnt in pl["agg"].items():
            if pl["agg_cols"] and sum(cnt.values()) == 1:
                preds.append(dict(zip(pl["agg_cols"], key)))
    while len(preds) < na:
        preds.append(naive_pred())
    preds = preds[:na]

    def single(pred, data):
        return sum(1 for r in data if _match(r, pred)) == 1

    main = [single(q, train) for q in preds]
    ctrl = [single(q, control) for q in preds]
    naive = [single(naive_pred(), train) for _ in range(na)]
    return main, ctrl, naive


LINK_A = ("zip", "gender")
LINK_B = ("birth_year", "occupation")


def linkability(rng, pl, train, control, dom, na) -> tuple[list[bool], list[bool], list[bool]]:
    """Anonymeter §5.2: the attacker holds two external datasets about the targets, A with
    (zip, gender) and B with (birth year, occupation), and uses the payload to link them: the
    nearest payload row to a target's A record and to its B record must be the same row (k=1).
    """
    def attack(targets):
        out = []
        acols = [c for c in LINK_A if c in pl["cols"]]
        bcols = [c for c in LINK_B if c in pl["cols"]]
        for t in targets:
            ia = _nearest(rng, pl["rows"], t, acols)
            ib = _nearest(rng, pl["rows"], t, bcols)
            out.append(ia is not None and ia == ib)
        return out

    main = attack(train[:na])
    ctrl = attack(control[:na])
    # Naive: link A to a uniformly random record of B among the targets.
    naive = [rng.randrange(na) == i for i in range(na)]
    return main, ctrl, naive


def inference(rng, pl, train, control, dom, na) -> tuple[list[bool], list[bool], list[bool]]:
    """Anonymeter §5.3: the attacker knows a target's QI values and infers the secret from
    the payload: the nearest row's secret, or the modal secret of the target's aggregate
    cell (the overall mode when the cell is absent)."""
    overall = Counter()
    if pl["agg"] is not None:
        for cnt in pl["agg"].values():
            overall.update(cnt)

    def guess(t):
        if pl["rows"]:
            return pl["rows"][_nearest(rng, pl["rows"], t, pl["cols"])]["secret"]
        if pl["agg"] is not None:
            cell = pl["agg"].get(tuple(t[c] for c in pl["agg_cols"])) or overall
            top = max(cell.values())
            return rng.choice(sorted(k for k, v in cell.items() if v == top))
        return rng.choice(dom["secret"])

    main = [guess(t) == t["secret"] for t in train[:na]]
    ctrl = [guess(t) == t["secret"] for t in control[:na]]
    naive = [rng.choice(dom["secret"]) == t["secret"] for t in train[:na]]
    return main, ctrl, naive


ATTACKS = {"S": singling_out, "L": linkability, "I": inference}


# ── one configuration, and the sweep ──────────────────────────────────────────────────────

def run_config(p: dict, component: str, dose: int, seed: int) -> dict:
    dom = domains(p)
    rng = random.Random(seed)
    train = make_records(rng, p["population"]["dataset_size"], dom, p)
    control = make_records(rng, p["population"]["dataset_size"], dom, p)
    pl = build_payload(rng, train, component, dose, dom, p)
    na = p["targets"]
    out = {"component": component, "dose": dose, "seed": seed, "bytes": payload_bytes(pl)}
    for axis, attack in ATTACKS.items():
        main, ctrl, naive = attack(random.Random(seed * 1009 + ord(axis)), pl, train, control, dom, na)
        rt, dt = st.wilson(sum(main), len(main))
        rc, dc = st.wilson(sum(ctrl), len(ctrl))
        rn, dn = st.wilson(sum(naive), len(naive))
        lo, hi = st.bootstrap(main, ctrl, st.risk_from_outcomes,
                              iterations=p["bootstrap"], seed=seed)
        out[axis] = {"r_train": rt, "d_train": dt, "r_control": rc, "d_control": dc,
                     "r_naive": rn, "d_naive": dn, "risk": st.risk(rt, rc),
                     "risk_lo": lo, "risk_hi": hi,
                     "valid": rt > rn,  # Anonymeter Eq. 2: weaker than naive = void
                     "ns_train": sum(main), "ns_control": sum(ctrl), "na": na}
    return out


def sweep(p: dict, seed: int | None = None) -> list[dict]:
    s = p["seed"] if seed is None else seed
    return [run_config(p, comp, dose, s) for comp in p["components"]
            for dose in p["components"][comp]["doses"]]


def monotonicity(results: list[dict], p: dict) -> list[dict]:
    """Per (component, axis): is risk non-decreasing in dose, and does the top dose's
    interval clear the zero dose's? D3: reported, never assumed."""
    out = []
    for comp, spec in p["components"].items():
        rows = sorted((r for r in results if r["component"] == comp), key=lambda r: r["dose"])
        for axis in ATTACKS:
            seq = [r[axis]["risk"] for r in rows]
            drops = sum(1 for a, b in zip(seq, seq[1:]) if b < a - p["monotone_tolerance"])
            rises = rows[-1][axis]["risk_lo"] > rows[0][axis]["risk_hi"]
            expected = axis in spec["axes"]
            out.append({"component": comp, "axis": axis, "expected": expected,
                        "monotone": drops == 0, "drops": drops, "rises": rises,
                        "passes": (drops == 0 and rises) if expected else None,
                        "series": seq})
    return out


# ── report ────────────────────────────────────────────────────────────────────────────────

def report(results, mono, p, record: bool) -> int:
    print(f"workload {WORKLOAD}  seed {p['seed']}  targets {p['targets']}  "
          f"dataset {p['population']['dataset_size']}  (synthetic, classical attackers)")
    print("risk = Anonymeter Eq.3 (r_train - r_control)/(1 - r_control); "
          "[lo, hi] = percentile bootstrap over targets; * = void (main <= naive, Eq. 2)\n")
    for comp in p["components"]:
        print(f"{comp}  (expected axes: {', '.join(p['components'][comp]['axes'])})")
        for r in (x for x in results if x["component"] == comp):
            cells = []
            for axis in ATTACKS:
                a = r[axis]
                mark = "" if a["valid"] else "*"
                cells.append(f"{axis} {a['risk']:+.3f}{mark} [{a['risk_lo']:+.3f},{a['risk_hi']:+.3f}]")
            print(f"  dose {r['dose']}  bytes {r['bytes']:7d}   " + "   ".join(cells))
    print("\nmonotonicity (D3)")
    failed = []
    for m in mono:
        verdict = ("PASS" if m["passes"] else "FAIL") if m["expected"] else "not expected"
        print(f"  {m['component']:<15} {m['axis']}  monotone={m['monotone']!s:<5} "
              f"rises={m['rises']!s:<5} {verdict}")
        if m["expected"] and not m["passes"]:
            failed.append(f"{m['component']}/{m['axis']}")
    if failed:
        print(f"\nDEMOTE (failed its own dose, V2/V3 — published as a negative): {', '.join(failed)}")

    if record:
        n = 0
        for r in results:
            for axis in ATTACKS:
                a = r[axis]
                # Bounds are rounded outwards to the recorded precision, never widened to fit:
                # an estimate outside its own interval is refused, not repaired (VM1.3b).
                lo = math.floor(a["risk_lo"] * 1e4) / 1e4
                hi = math.ceil(a["risk_hi"] * 1e4) / 1e4
                if not lo <= round(a["risk"], 4) <= hi:
                    print(f"NOT RECORDED {r['component']}/dose{r['dose']}/{axis}: risk "
                          f"{a['risk']:+.4f} outside its bootstrap interval [{lo}, {hi}]")
                    continue
                m = result_sink.Measurement(
                    metric=f"exposure_risk_{axis}", value=round(a["risk"], 4), units="risk",
                    workload=f"{WORKLOAD}/{r['component']}/dose{r['dose']}", n=a["na"],
                    arm=r["component"], seed=r["seed"],
                    ci_low=lo,
                    ci_high=hi,
                    ci_method=f"percentile-bootstrap-{p['bootstrap']}-over-targets",
                    notes=(f"r_train {a['r_train']:.4f}±{a['d_train']:.4f}, r_control "
                           f"{a['r_control']:.4f}±{a['d_control']:.4f}, r_naive {a['r_naive']:.4f} "
                           f"(Wilson, Anonymeter Eq.1); valid={a['valid']}; payload bytes {r['bytes']}; "
                           f"prereg sha256 {PREREG_PIN.read_text().split()[0][:12]}"),
                    caveat=CAVEAT)
                result_sink.validate(m)
                result_sink.write(m)
                n += 1
        print(f"\nrecorded {n} measurement(s) through benchmarks/lib/result.py")
    return 0


# ── self-test ─────────────────────────────────────────────────────────────────────────────

def self_test() -> int:
    """Guards on the instrument, run in the gate. A small population, so it is quick."""
    failures: list[str] = []

    def check(cond, msg):
        if not cond:
            failures.append(msg)

    # 1. The estimator is Anonymeter's: Wilson centre, and Eq. 3 on the paper's own example
    #    (r_train 0.9, r_control 0.8 gives R = 0.5).
    r, d = st.wilson(0, 100)
    check(r > 0.0, "the point estimate must be the Wilson centre, not N_S/N_A (Eq. 1)")
    check(abs(st.risk(0.9, 0.8) - 0.5) < 1e-12, "Eq. 3 on the paper's worked example must give 0.5")
    r, d = st.wilson(50, 100)
    check(abs(r - 0.5) < 1e-12 and abs(d - 0.0965) < 5e-4, f"Wilson 50/100 gave {r}±{d}")

    p = load_prereg()
    small = json.loads(json.dumps(p))
    small["targets"] = 120
    small["population"]["dataset_size"] = 240
    small["bootstrap"] = 200

    # 2. Determinism: the same seed gives the same results.
    a = run_config(small, "qi_fields", 4, 7)
    b = run_config(small, "qi_fields", 4, 7)
    check(a == b, "the sweep is not deterministic for a fixed seed")

    # 3. Zero dose discloses nothing: no axis may show risk whose interval excludes zero
    #    from above. A leak at dose 0 means the harness leaks, not the payload.
    for comp in ("qi_fields", "entities", "real_values"):
        z = run_config(small, comp, 0, 11)
        for axis in ATTACKS:
            check(z[axis]["risk_lo"] <= 0.0,
                  f"{comp} dose 0 shows {axis} risk {z[axis]['risk']:+.3f} with lo above zero")

    # 4. The full dose of quasi-identifiers must single out: if this fails the attack is
    #    broken, and every 'negative' result it produced would be an artefact.
    full = run_config(small, "qi_fields", 4, 11)
    check(full["S"]["risk_lo"] > 0.3, f"4 QI fields single out only {full['S']['risk']:+.3f}")
    check(full["I"]["risk_lo"] > 0.3, f"4 QI fields with the secret infer only {full['I']['risk']:+.3f}")

    # 5. Surrogates are not disclosure: with every QI a surrogate the attacker has nothing.
    sur = run_config(small, "real_values", 0, 11)
    check(sur["S"]["risk"] < 0.15, f"all-surrogate payload singles out at {sur['S']['risk']:+.3f}")

    # 6. The control absorbs generic inference: the secret is correlated with occupation,
    #    so the control attack must succeed above the naive rate at dose 4.
    check(full["I"]["r_control"] > full["I"]["r_naive"],
          "control inference is not above naive, so the population carries no generic signal "
          "and the control correction is untested")

    # 7. Monotonicity is computed, not assumed: a series that drops is reported as one.
    fake = [{"component": "qi_fields", "dose": d,
             **{ax: {"risk": v, "risk_lo": v - 0.01, "risk_hi": v + 0.01} for ax in ATTACKS}}
            for d, v in enumerate([0.0, 0.3, 0.1, 0.4, 0.5])]
    one = {"components": {"qi_fields": {"axes": ["S"], "doses": [0, 1, 2, 3, 4]}},
           "monotone_tolerance": p["monotone_tolerance"]}
    m = [x for x in monotonicity(fake, one) if x["axis"] == "S"][0]
    check(not m["monotone"] and m["passes"] is False, "a dropping series was reported monotone")

    # 8. The pre-registration is frozen: an edited design must be refused.
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        global PREREG
        saved = PREREG
        PREREG = pathlib.Path(td) / "p.json"
        PREREG.write_bytes(saved.read_bytes() + b" ")
        try:
            load_prereg()
            check(False, "an edited pre-registration was accepted (V1)")
        except SystemExit:
            pass
        finally:
            PREREG = saved

    check("synthetic" in CAVEAT.lower() and "not a measurement of loke" in CAVEAT.lower(),
          "the caveat must say the data are synthetic and not loke's requests")

    if failures:
        print(f"SELF-TEST FAILED — {len(failures)} guard(s):", file=sys.stderr)
        for f in failures:
            print("  - " + f, file=sys.stderr)
        return 1
    print("self-test passed: 8 guard groups (estimator, determinism, zero dose, attack power, "
          "surrogates, control, monotonicity, pre-registration)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--record", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--json", metavar="FILE", help="also write the raw results as JSON")
    ap.add_argument("--seeds", type=int, default=1, metavar="K",
                    help="also rerun the sweep on K-1 further seeds and report whether each "
                         "monotonicity verdict holds on every one (a stability check, V4)")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test()
    p = load_prereg()
    results = sweep(p)
    mono = monotonicity(results, p)
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps({"results": results, "monotonicity": mono},
                                                      indent=1, sort_keys=True))
    rc = report(results, mono, p, args.record)
    if args.seeds > 1:
        print(f"\nverdict stability over {args.seeds} seeds ({p['seed']}..{p['seed'] + args.seeds - 1})")
        tallies = {(m["component"], m["axis"]): [m["passes"]] for m in mono if m["expected"]}
        for k in range(1, args.seeds):
            for m in monotonicity(sweep(p, p["seed"] + k), p):
                if m["expected"]:
                    tallies[(m["component"], m["axis"])].append(m["passes"])
        for (comp, axis), v in tallies.items():
            print(f"  {comp:<15} {axis}  passes on {sum(v)} of {len(v)} seeds")
    return rc


if __name__ == "__main__":
    sys.exit(main())
