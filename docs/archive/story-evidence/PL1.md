# PL1 — story evidence

Full text of the Done rows of epic PL1, moved verbatim from [epics-and-stories.md](../../epics-and-stories.md)
on 2026-12-24. The backlog holds each row's ID, size, status and one-line summary; what was built,
measured and verified is here. Dated text describes the tree on its date.

## PL1.1

Status: **Done** — 2026-09-23, verified by linking not by inspection

<!-- begin PL1.1 -->
**Fix entity collision** — Three uncoordinated generators became one. `ner.makenerplaceholder` and `ner_local.labeltoplaceholder` both **hardcoded `_NER_1]`**, so every NER-detected PERSON got the identical surrogate; `presidio.tk` generated one and never recorded it; and `regex.tk` built a map the `$piidetectionresult` had no field to carry, making the repo's only `addentry` call site dead. Now: layers detect only, and `ph.assignplaceholders(entities;requestid)` runs once in `pipeline.run` between `dedupentities` and anonymisation, indexing each entity as `1 + (count of earlier entities of the same type)` — one generator, one counter, so a fourth layer cannot reintroduce the collision. Salted with the request id, which also closes the injection vector (a user typing a literal `[PERSON_1]` used to get a different person's real name back) and answers PL1.3's per-request arm. `ph.applytotext` is now the single substitution loop and orders **longest value first**: given `Bob` and `Bob Jones`, shortest-first left `[PERSON_1] Jones` — half a name replaced and the surname forwarded in the clear. **The defect, before the fix, quoted from the test:** `[PERSON_NER_1] reviewed it and [PERSON_NER_1] approved it` restored to `Alice Smith reviewed it and Alice Smith approved it` — Bob Jones erased and his action attributed to Alice. `tests/unit/privacy/test_placeholder_collision.tk` holds it, importing the real modules
<!-- end PL1.1 -->

## PL1.9

Status: **Done**

<!-- begin PL1.9 -->
*Done 2026-09-23.* **`dedupentities` was order-dependent, and the old rule leaked** — `overlapsbetter` dropped a candidate on mere span overlap, evaluated only against the prefix kept so far, so the same two detections in different arrival orders produced different entity lists. Worse, measured: "Bob" (0.95) overlapping "Bob Jones" (0.78) discarded the **longer** entity, and the anonymised prompt was `[PERSON_…] Jones signed.` — the surname forwarded to the provider in the clear. A second leak path, independent of the one PL1.1 closed. Replaced by `strictlyshadows` + `shadowedbyany`, evaluated over the **whole** input list: a candidate is dropped only when another entity's span covers it, its value **strictly contains** the candidate's, and it is at least as confident. Value containment is the load-bearing part — dropping an entity means nothing substitutes its value, so it is only safe when a survivor's value contains it, which `applytotext`'s longest-first order then handles. The relation is transitive and antisymmetric, so survivors are the maximal elements and no pair can shadow each other into both being dropped. **Spanless entities are explicitly out of scope and cannot be made order-independent**: the regex layer sets `start:0;end:0` on everything (PL1.7), so every span is identical and empty; requiring a non-empty span on both sides means such an entity neither shadows nor is shadowed, which is byte-for-byte the previous outcome. 41 assertions, 7 of them red against the unmodified pipeline. *Amended 2026-09-23:* PL1.7 has since landed and the regex layer reports real spans, so shadowing is live for it and the spanless carve-out described here now covers the two NER layers only. The 41 assertions are unaffected and still pass — that test builds its spans by hand and never calls the detector
<!-- end PL1.9 -->

## PL1.10

Status: **Done**

<!-- begin PL1.10 -->
**`patautfn` and `patauabn` were unanchored, so every Australian mobile was also a Tax File Number** — Found 2026-09-23 by AD1.8, the first time the privacy harness had ever run. `patautfn` matches three groups of three digits, so it matched the trailing nine digits of "0412 345 678": the phone case reported **two** entities and the sensitivity escalated CONFIDENTIAL → **RESTRICTED**. `patauabn` did the same to any 11-digit run. Over-detection is fail-safe for redaction and **not** for sensitivity — that label drives routing and gating, so a phone number silently promoted a request to the most restricted tier. Fixed by a boundary check rejecting a match with a digit immediately either side, applied to the seven bare-digit-run patterns, **inside the detection loop before the sensitivity maximum is taken** so a rejected match cannot escalate the label. It could not be done with a regex anchor: toke's engine has no `\b` and exposes **no match offset at all**, so it needed PL1.7's spans first. `au_tfn` is additionally gated on its real weighted-modulus checksum. *Done 2026-09-23. **Measured, both ways:** precision 0.700 → **0.894**, false positives 36 → **10**, recall byte-identical on all three definitions — 26 of 36 false positives removed at zero recall cost. Recorded in `docs/metrics-baseline.md` as a second dated block rather than by overwriting the first, because the 2026-09-19 figures are what earlier claims were made against. The corpus generator was also corrected: it built the dash-separated adversarial TFN by bumping a valid number's last digit, breaking the checksum while still labelling it `AU_TFN, expected_detected: true` — so 4 of 16 positives asserted that a non-TFN must be detected as one, which is exactly what would have made checksum gating look like a 25% recall loss. `ssn_us` is deliberately not checksum-gated (its rules are not a single modulus), which is why 10 false positives remain. Remaining tail: `au_tfn` still fires inside `au_abn`, where the boundary check cannot help because the neighbouring characters are spaces.*
<!-- end PL1.10 -->

## PL1.6

Status: **Done** — 2026-09-24

<!-- begin PL1.6 -->
**The local NER layer is unreachable, and would drop its own results if it ran** — Found 2026-09-23 (PL1.1). Three defects in `core.privacy.ner_local`: (a) `nerlocalparseentities` evaluates `mt items {...}` and **discards it**, then returns the original `entities`, so a successful parse drops the entity — the same discarded-value class as the old `addentry`; (b) it handles a single `item` rather than looping the array, so at most one entity could ever be parsed; (c) the whole file types entity lists as `@i64`, erasing the element type. And it does not matter yet, which is the fourth defect: **`pipeline.run` never calls `ner_local` at all** — only the Ollama-hosted `core.privacy.ner`. So loke ships a local NER layer that no request path can reach. Decide whether it is a layer or dead code, then either wire it through the filter registry and fix (a)–(c), or delete it and withdraw any claim that depends on it

**Done 2026-09-24 — decided: dead code, deleted.** Verified before deleting: (i) no module imports `core.privacy.nerlocal` (grep over `packages/`, `src/`, `tests/`; only an archived test and comments); (ii) its in-process path sits on `core.models.infer` over `std.infer`, which is a **stub** in toke (T-11: `isloaded` is always false, `generate` returns a sentinel), so the path could never run; (iii) its only other branch called `core.privacy.ner` with a hardcoded URL — a duplicate of the layer the pipeline already calls. So (a)–(c) are moot rather than fixed. No claim depended on it: claims.md A3 cites `ner.tk`, not this file. `docs/privacy-filters.md` and `docs/test-coverage.md` updated; build green without it. There is no failing test to show for a deletion; the evidence is the absence above. Writing this found that the layer A3 **does** cite detects nothing either — PL1.12 — and A3 is downgraded to `partial`.
<!-- end PL1.6 -->

## PL1.7

Status: **Done**

<!-- begin PL1.7 -->
*Done 2026-09-23.* **The regex layer supplies no spans, so overlap resolution cannot work on it** — Found 2026-09-23 (PL1.1). `regex.rundetection` set `start:0;end:0` on **every** entity it emitted, so `strictlyshadows` compared the same empty span every time and shadowing never fired for the only detection layer that runs without a network sidecar. **This story's own premise was wrong and is corrected here:** toke's regex engine exposes **no match offset anywhere** — `str.findall`, `str.find`, `str.matches`, `str.countre` and `str.replacere` are all typed `(i64,i64)->i64` in the stdlib interface and none returns a position — so "the regex engine has them" was not true. The offsets are recovered from the matched **value** instead: `str.indexof` over the remainder of the text from a cursor that advances past each match, which relies on `str.findall` returning matches left-to-right (measured, on a 19-digit run). A value occurring twice therefore gets two distinct spans rather than the first one twice — measured on `"0412 345 678 and again 0412 345 678"`, now spans 0–12 and 23–35. A value that cannot be located from the cursor keeps the old `0/0` rather than being given an invented offset, because a fabricated span would silently mis-drive dedup. Shadowing is now live for this layer; the spanless carve-out documented in PL1.9 covers the two NER layers only. 41 assertions in `tests/unit/privacy/test_regex_spans.tk`. The 41 in `test_placeholder_collision.tk` stay green **unchanged**, because that test constructs its spans by hand and never calls the detector
<!-- end PL1.7 -->

## PL1.8

Status: **Done** — 2026-09-24

<!-- begin PL1.8 -->
**Presidio confidence scores read as zero** — Found 2026-09-23 (PL1.1). `presidio.parseentityitem` reads `score` with `json.i64` into an `f64` field, so a score of 0.92 arrives as 0. Currently harmless only because `mapconfidence` is used instead and `.score` is never read — which is its own smell, since the field exists, is populated wrongly, and is load-bearing for AD1.3's per-layer marginal value and for any confidence threshold in `$layerconfig`. Same family as LS1.1i, in a file that sweep did not cover

**Done 2026-09-24.** `parseentityitem` reads `score` with `json.f64`, falling back to `0.0` on `$jsonerr` (which std.json also reports for a literal `0`, T-33, so the fallback is exact). `tests/unit/privacy/test_presidio_parse.tk` (new) asserts 0.92, 0.55 and 1.0 arrive as themselves and that a missing score reads 0.0. **Mutation-checked:** with `json.i64` restored, four assertions go red. Still not done by this row: `topiientities` assigns confidence from `mapconfidence(entitytype)` and ignores `.score`; whether the real score should replace the per-type constant is AD1.3's decision, not taken here. And the field could not have been read at all before PL1.11 — see there.
<!-- end PL1.8 -->

## PL1.11

Status: **Done** — 2026-09-24

<!-- begin PL1.11 -->
**The Presidio client could not parse any non-error answer** — Found 2026-09-24 writing PL1.8's test. `/analyze` answers with a top-level JSON array, and `presidio.parseentities` called `json.getarr(arr;"")`, which looks up the key `""` in an object: std.json's key scan returns not-found for text that does not begin with `{`, `getarr` returns a null array handle, and `items.len` reads address -8. **The first line of the new test crashed with SIGSEGV against the unfixed code.** So with `use_presidio` on and a sidecar up, every request that Presidio answered took the process down; nothing noticed because no test and no deployment has ever run the sidecar (claims.md A4). Fixed with `json.parsearray` plus a per-element `json.dec`, iterated with the null-safe `str.arraylen`; `[]` parses to zero entities. The same `json.getarr(arr;"")` call is in `core.privacy.ner` and `core.privacy.ner_local` — filed as PL1.12 for the former; the latter is PL1.6.
<!-- end PL1.11 -->

## PL1.12

Status: **Done** — 2026-09-24

<!-- begin PL1.12 -->
**The Ollama NER layer detects nothing and reports itself healthy** — Found 2026-09-24 (PL1.11), and **executed, not inferred**: a probe test against the real `core.privacy.ner` got **zero** entities from `parsecontent("[{\"type\":\"PERSON\",\"value\":\"Alice\"}]")` and zero from `parseresponse` on a well-formed Ollama `/api/chat` body. Three defects, each sufficient: (1) `buildentities` calls `json.getarr(arr;"")` on a top-level array, which is the PL1.11 null-handle defect — here it does not crash only because the loop uses the null-safe `str.arraylen`, so it silently yields nothing; (2) `parseobj` reads `json.str(obj;"message.content")`, and std.json's key scan has no dotted-path support, so `content` is empty for every response; (3) `detectentities` splices the user's prompt into the request JSON unescaped, so any prompt containing a quote or newline sends malformed JSON. `pipeline.run` counts the stage as **completed** with 0 entities, so with `use_ner` on the pipeline believes a second detection layer ran when it contributed nothing — the fail-closed count in NC1.9 is inflated by a layer that cannot detect. Fix all three and assert entity recovery from a canned Ollama body; the sidecar round trip needs a separate test.

**Done 2026-09-24.** All three fixed: the reply is read with `json.parsearray` and a per-element `json.dec`; `message` is fetched with `json.getval` and `content` read from it in a second step; the request body is built by `requestbody`, which escapes the prompt with `shared.jsonobj.escape` (std.json's `json.enc` leaves newlines raw, T-45), and the system message now names the `type`/`value` fields the parser reads. `tests/unit/privacy/test_ner_parse.tk` (new). **Mutation-checked:** against the old parse and body code, 5 assertions and the guarded branch go red. Not covered: a live Ollama round trip, and whether a given model follows the requested format. claims.md A3 stays `partial` for that reason.
<!-- end PL1.12 -->
