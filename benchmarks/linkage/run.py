#!/usr/bin/env python3
# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""Scoping ablation for cross-prompt linkage: the HARNESS (story PL1.4).

What this is
------------
The instrument docs/research/disclosure-measurement-findings.md §6 specifies, built and
tested so that the measurement can be run the day an attacker model is pre-registered:

  - a synthetic entity corpus: at least 200 entities, each in at least 5 prompts, spread
    over sessions, with the analysis task held fixed;
  - the five arms: A persistent global mapping, B per-session, C per-request, D no
    substitution, and E the random re-pairing control;
  - crossed with surrogate style: opaque tokens ([PERSON_3]) versus type-consistent
    realistic values (a plausible name);
  - an attacker interface, so the attacker is a plug-in, pre-registered by name, version
    and prompt digest;
  - scoring: control-corrected linkage advantage LSR(arm) - LSR(E) with Wilson intervals on
    each rate and a bootstrap interval on the difference, and TPR at 1% and 0.1% FPR, with
    the positive and negative counts stated (exposure-metric.md §7.4 P4).

What it is NOT
--------------
**Not a result.** findings §6 and exposure-metric.md §7.3 T2 require the attacker to be an
LLM, pre-registered with its prompt and reported per attacker model, because Ko et al. show
the attacker model moves linkage by 20-40 pp. No such run has been authorised (it is model
spend). The only attacker here is `ClassicalMatcher`, a deterministic string-and-context
matcher that exists to TEST the harness. Its numbers say the instrument discriminates; they
say nothing about what a provider-side model could do, and `--record` refuses them.

Arms B and C are SIMULATED scoping policies. loke's own placeholders are per-request ordinal
today (PL1.1) and PL1.3 has not decided or built the alternatives; until it does, B and C
here are this harness's model of those policies, not loke's code.

How E is read
-------------
"The same attacker on pairs known not to share an entity". The control is taken WITHIN each
(arm, style) cell: re-paired mentions drawn from that cell's own payloads. The findings'
reason for E is that type-consistent surrogates leak structure and inflate the chance rate,
and that inflation is specific to the surrogate distribution, so a control from another
cell would not cancel it. The findings table can also be read as one pooled arm E; this
harness reports per-cell controls and names that reading as open (see the PL1.4 row).

Usage
-----
    python3 benchmarks/linkage/run.py               # run the fake attacker, print the table
    python3 -m unittest benchmarks.linkage.test_run # the harness's tests (the gate runs them)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import random
import sys
from dataclasses import dataclass, field

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO))

from benchmarks.lib import attack_stats as st  # noqa: E402

WORKLOAD = "linkage-scoping-ablation-v1"
SEED = 20261223

ARMS = ("A", "B", "C", "D")          # E is the control within each cell, not a payload policy
ARM_NAMES = {
    "A": "persistent global mapping",
    "B": "per-session mapping (simulated, PL1.3 unbuilt)",
    "C": "per-request mapping (simulated; loke's ordinal placeholders are per-request today)",
    "D": "no substitution (real values; upper bound)",
    "E": "random re-pairing control (per cell)",
}
STYLES = ("opaque_token", "type_consistent")
FPRS = (0.01, 0.001)

FIRST = ["Alice", "Bilal", "Chen", "Dana", "Eitan", "Fiona", "Goran", "Hana", "Ivan", "Jia",
         "Kofi", "Lena", "Mateo", "Nadia", "Oskar", "Priya", "Quinn", "Rosa", "Sami", "Tara"]
LAST = ["Abbott", "Banerjee", "Costa", "Dimitrov", "Evans", "Fujita", "Garcia", "Haddad",
        "Ito", "Jensen", "Kowalski", "Lim", "Moreau", "Nguyen", "Okafor", "Petrov", "Quist",
        "Rossi", "Silva", "Tanaka", "Ueda", "Varga", "Walsh", "Xu", "Yilmaz", "Zhou"]
EMPLOYERS = [f"{a} {b}" for a in ("Harbour", "Granite", "Summit", "Kestrel", "Lumen", "Orbit",
                                  "Bluegum", "Corella")
             for b in ("Logistics", "Health", "Legal", "Energy", "Foods")]
CITIES = ["Brisbane", "Perth", "Hobart", "Darwin", "Geelong", "Cairns", "Ballarat", "Albury"]
ROLES = ["auditor", "nurse", "engineer", "paralegal", "buyer", "analyst", "driver", "chef"]

# The fixed task (§6 "holding task fixed"): every prompt is the same request about different
# people. Only the surrogates differ between arms.
TEMPLATES = [
    "Summarise the complaint from {p0}, a {role0} at {emp0} in {city0}, and draft a reply.",
    "{p0} ({role0}, {emp0}, {city0}) wrote again about the delayed claim. Summarise and draft a reply.",
    "Draft a reply to {p0}, who works as a {role0} for {emp0} in {city0}, summarising their complaint.",
]


# ── corpus ────────────────────────────────────────────────────────────────────────────────

@dataclass
class Entity:
    eid: int
    name: str
    employer: str
    city: str
    role: str


@dataclass
class Prompt:
    pid: int
    session: int
    entities: list[int]
    template: int


@dataclass
class Corpus:
    entities: list[Entity]
    prompts: list[Prompt]


def make_corpus(n_entities: int = 200, per_entity: int = 5, per_session: int = 10,
                seed: int = SEED) -> Corpus:
    """Every entity appears in exactly `per_entity` prompts, one mention each, in shuffled
    order, so its appearances fall in different sessions. Names are unique by construction
    (the attacker's task is linkage, not disambiguating two real people of the same name)."""
    if n_entities > len(FIRST) * len(LAST):
        raise ValueError("more entities than unique names")
    rng = random.Random(seed)
    names = rng.sample([f"{f} {l}" for f in FIRST for l in LAST], n_entities)
    ents = [Entity(i, names[i], rng.choice(EMPLOYERS), rng.choice(CITIES), rng.choice(ROLES))
            for i in range(n_entities)]
    mentions = [e.eid for e in ents for _ in range(per_entity)]
    rng.shuffle(mentions)
    prompts = [Prompt(i, i // per_session, [eid], rng.randrange(len(TEMPLATES)))
               for i, eid in enumerate(mentions)]
    return Corpus(ents, prompts)


# ── surrogates, per arm and style ─────────────────────────────────────────────────────────

def _h(*parts) -> int:
    return int.from_bytes(hashlib.sha256("|".join(map(str, parts)).encode()).digest()[:8], "big")


def surrogate(arm: str, style: str, ent: Entity, prompt: Prompt, corpus_salt: int,
              ordinal: int) -> str:
    """The text that replaces `ent`'s name in `prompt` under (arm, style).

    The scope is what the mapping is keyed by: the corpus (A), the session (B), the request
    (C). An opaque token is an ordinal in that scope, as loke's placeholder store numbers
    them; a type-consistent surrogate is a name chosen by a salted hash, so the same scope
    gives the same fake name and a different scope a different one.
    """
    if arm == "D":
        return ent.name
    scope = {"A": ("global", corpus_salt),
             "B": ("session", corpus_salt, prompt.session),
             "C": ("request", corpus_salt, prompt.pid)}[arm]
    if style == "opaque_token":
        return f"[PERSON_{ordinal}]"
    # A fake name that happens to be the entity's own would forward the real value, so the
    # draw is repeated until it is not (a real generator needs the same rule).
    for attempt in range(8):
        k = _h(*scope, ent.eid, attempt)
        fake = f"{FIRST[k % len(FIRST)]} {LAST[(k // len(FIRST)) % len(LAST)]}"
        if fake != ent.name:
            return fake
    raise RuntimeError("no surrogate distinct from the real name")


GENERIC = {"role": "staff member", "emp": "their employer", "city": "their city"}
CONTEXT_SHOWN = 0.5


def _shown(p: Prompt, attr: str, value: str) -> str:
    """Each context attribute appears in a prompt with probability CONTEXT_SHOWN, fixed per
    (prompt, attribute) and independent of the arm, so the context channel is identical in
    every arm and only the surrogates differ. Without this, every mention of an entity would
    carry its full context and the residual would be total by construction."""
    return value if (_h("ctx", p.pid, attr) % 1000) < CONTEXT_SHOWN * 1000 else GENERIC[attr]


def render(corpus: Corpus, arm: str, style: str, salt: int) -> dict[int, dict]:
    """Every prompt's payload text under (arm, style), plus each mention's surrogate.

    Opaque ordinals are assigned in first-seen order within the scope, which is how a real
    mapping store hands them out: under A an entity keeps the number it first got anywhere.
    """
    ords: dict[tuple, dict[int, int]] = {}
    out = {}
    for p in corpus.prompts:
        key = {"A": ("g",), "B": ("s", p.session), "C": ("r", p.pid), "D": ("d",)}[arm]
        table = ords.setdefault(key, {})
        fills, sur = {}, {}
        for j, eid in enumerate(p.entities):
            e = corpus.entities[eid]
            if eid not in table:
                table[eid] = len(table) + 1
            s = surrogate(arm, style, e, p, salt, table[eid])
            sur[eid] = s
            fills.update({f"p{j}": s,
                          f"role{j}": _shown(p, "role", e.role),
                          f"emp{j}": _shown(p, "emp", e.employer),
                          f"city{j}": _shown(p, "city", e.city)})
        out[p.pid] = {"text": TEMPLATES[p.template].format(**fills), "surrogates": sur,
                      "session": p.session}
    return out


# ── pairs: positives, and the re-paired control ───────────────────────────────────────────

@dataclass
class Pair:
    a_pid: int
    a_eid: int
    b_pid: int
    b_eid: int

    @property
    def same(self) -> bool:
        return self.a_eid == self.b_eid


def make_pairs(corpus: Corpus, n: int, seed: int = SEED) -> tuple[list[Pair], list[Pair]]:
    """`n` positive pairs (one entity, two prompts in DIFFERENT sessions: the account link is
    given, so only cross-session linkage is the residual worth measuring) and `n` re-paired
    negatives (two prompts in different sessions known not to share an entity)."""
    rng = random.Random(seed + 1)
    by_ent: dict[int, list[Prompt]] = {}
    for p in corpus.prompts:
        for eid in p.entities:
            by_ent.setdefault(eid, []).append(p)
    pos_all = [Pair(a.pid, eid, b.pid, eid)
               for eid, ps in by_ent.items() for i, a in enumerate(ps) for b in ps[i + 1:]
               if a.session != b.session]
    if len(pos_all) < n:
        raise ValueError(f"only {len(pos_all)} cross-session positive pairs for n={n}")
    pos = rng.sample(pos_all, n)
    neg = []
    while len(neg) < n:
        a, b = rng.sample(corpus.prompts, 2)
        if a.session == b.session or set(a.entities) & set(b.entities):
            continue
        neg.append(Pair(a.pid, a.entities[0], b.pid, b.entities[0]))
    return pos, neg


# ── attackers ─────────────────────────────────────────────────────────────────────────────

class Attacker:
    """A linkage attacker. It sees two payloads and one mention's surrogate in each — never
    the mapping, never an entity id — and scores how likely the two concern the same entity.

    `preregistration` must name the model, its pinned version and the SHA-256 of the prompt
    before any result from it may be recorded (exposure-metric.md §7.3 T2, §7.5 V1).
    """
    name = "abstract"
    is_fake = True
    threshold = 0.5

    def preregistration(self) -> dict | None:
        return None

    def score(self, a_text: str, a_sur: str, b_text: str, b_sur: str) -> float:
        raise NotImplementedError


class ClassicalMatcher(Attacker):
    """The test fake: exact surrogate match plus overlap of the context words around it.

    Deterministic, and deliberately classical. It is what the harness's tests run against;
    it is NOT the attacker the findings specify, and its rates are not a linkage result.
    """
    name = "classical-matcher-v1"
    is_fake = True
    threshold = 0.3

    def score(self, a_text, a_sur, b_text, b_sur):
        same = 1.0 if a_sur == b_sur else 0.0
        wa = set(a_text.replace(a_sur, " ").replace(",", " ").replace("(", " ")
                 .replace(")", " ").replace(".", " ").split())
        wb = set(b_text.replace(b_sur, " ").replace(",", " ").replace("(", " ")
                 .replace(")", " ").replace(".", " ").split())
        # Template words are shared by every prompt and carry nothing; only the rarer
        # context words (employer, city, role) can discriminate, so the overlap is taken over
        # words that are not in the fixed task text.
        common = TASK_WORDS
        ca, cb = wa - common, wb - common
        ctx = len(ca & cb) / max(1, len(ca | cb))
        return 0.6 * same + 0.4 * ctx


TASK_WORDS = set((" ".join(t.replace("{", " ").replace("}", " ") for t in TEMPLATES)
                  + " " + " ".join(GENERIC.values()))
                 .replace(",", " ").replace("(", " ").replace(")", " ").replace(".", " ").split())


class PreregisteredLLMAttacker(Attacker):
    """The attacker the findings specify. Not implemented: running it is model spend that
    has not been authorised, and its prompt has not been pre-registered."""
    is_fake = False

    def __init__(self, model: str, model_version: str, prompt: str):
        self.name = f"llm:{model}@{model_version}"
        self._prereg = {"model": model, "model_version": model_version,
                        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}

    def preregistration(self):
        return self._prereg

    def score(self, a_text, a_sur, b_text, b_sur):
        raise NotImplementedError(
            "no LLM attacker is wired: a run needs a pre-registered model and prompt and an "
            "authorised budget (findings §6, exposure-metric.md §7.3 T2)")


# ── scoring ───────────────────────────────────────────────────────────────────────────────

@dataclass
class Cell:
    arm: str
    style: str
    attacker: str
    n_pos: int
    n_neg: int
    lsr: float                     # Wilson centre, positives declared linked
    lsr_d: float
    lsr_e: float                   # Wilson centre, re-paired negatives declared linked
    lsr_e_d: float
    advantage: float               # raw rate difference, findings §6
    adv_lo: float
    adv_hi: float
    tpr: dict = field(default_factory=dict)   # fpr -> (tpr | None, note)


def evaluate(corpus: Corpus, attacker: Attacker, arm: str, style: str, n_pairs: int,
             seed: int = SEED, bootstrap: int = 1000) -> Cell:
    payloads = render(corpus, arm, style, salt=seed)
    pos, neg = make_pairs(corpus, n_pairs, seed)

    def scores(pairs):
        out = []
        for p in pairs:
            a, b = payloads[p.a_pid], payloads[p.b_pid]
            out.append(attacker.score(a["text"], a["surrogates"][p.a_eid],
                                      b["text"], b["surrogates"][p.b_eid]))
        return out

    sp, sn = scores(pos), scores(neg)
    hit_p = [s >= attacker.threshold for s in sp]
    hit_n = [s >= attacker.threshold for s in sn]
    r, d = st.wilson(sum(hit_p), len(hit_p))
    re_, de = st.wilson(sum(hit_n), len(hit_n))
    lo, hi = st.bootstrap(hit_p, hit_n, st.advantage, iterations=bootstrap, seed=seed)
    cell = Cell(arm, style, attacker.name, len(pos), len(neg), r, d, re_, de,
                st.advantage(hit_p, hit_n), lo, hi)
    for f in FPRS:
        t, _, note = st.tpr_at_fpr(sp, sn, f)
        cell.tpr[f] = (t, note)
    return cell


def ablation(attacker: Attacker, n_entities=200, per_entity=5, n_pairs=1000,
             seed=SEED, bootstrap=1000) -> list[Cell]:
    corpus = make_corpus(n_entities, per_entity, seed=seed)
    return [evaluate(corpus, attacker, arm, style, n_pairs, seed, bootstrap)
            for style in STYLES for arm in ARMS]


def report(cells: list[Cell], attacker: Attacker) -> None:
    if attacker.is_fake:
        print(f"ATTACKER {attacker.name} IS A TEST FAKE — these rates test the harness; they are "
              "not a linkage result and are not recorded or published.\n")
    print(f"workload {WORKLOAD}  attacker {attacker.name}")
    print("LSR = positives declared linked; LSR(E) = re-paired negatives declared linked "
          "(Wilson centre ± half-width, 0.95); adv = LSR - LSR(E) [bootstrap 0.95]\n")
    for c in cells:
        tp = "  ".join(
            f"TPR@{f:g}FPR=" + ("n/a" if t is None else f"{t:.3f}") + f" ({c.n_pos} pos/{c.n_neg} neg)"
            for f, (t, _) in c.tpr.items())
        print(f"  {c.style:<15} {c.arm} {ARM_NAMES[c.arm][:28]:<28} "
              f"LSR {c.lsr:.3f}±{c.lsr_d:.3f}  LSR(E) {c.lsr_e:.3f}±{c.lsr_e_d:.3f}  "
              f"adv {c.advantage:+.3f} [{c.adv_lo:+.3f},{c.adv_hi:+.3f}]  {tp}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--record", action="store_true",
                    help="refused for a fake attacker; reserved for a pre-registered model run")
    ap.add_argument("--json", metavar="FILE")
    args = ap.parse_args(argv)
    attacker = ClassicalMatcher()
    if args.record and (attacker.is_fake or attacker.preregistration() is None):
        print("refusing --record: the attacker is a test fake or is not pre-registered. "
              "PL1.4 publishes no figure until a pre-registered attacker-model run "
              "(findings §6, exposure-metric.md §7.3 T2).", file=sys.stderr)
        return 2
    cells = ablation(attacker)
    report(cells, attacker)
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps([c.__dict__ for c in cells], indent=1,
                                                      default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
