#!/usr/bin/env bash
# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
#
# smoke_e2e.sh — the whole request path, end to end: moke -> loke -> a model -> back.
#
# It runs a fake Ollama (scripts/lib/fake_ollama.py) that records every request, then loke,
# then moke, each from a scratch copy with a throwaway HOME, so no real provider key and no
# real audit trail is touched. It POSTs a prompt containing a synthetic email address to
# moke's /api/pipeline and asserts three things:
#
#   1. the request succeeds end to end;
#   2. the MODEL never received the email address, only a placeholder;
#   3. the USER got the email address back, restored by loke.
#
# The first time this path ran at all was 2026-09-25. Before that, moke called `http.post`,
# which registers a server route rather than making a request, and moke believed loke was
# down whenever it was up (SO_REUSEPORT fooled the port probe, and process.wait read exit
# code 0 as failure).
#
# The components talk to each other on fixed ports (loke 11430, moke 11432, Ollama 11434).
# If any is taken, this script says so and exits 0 without running: it does not touch
# something you have running. It reports that as SKIPPED, loudly, and not as a pass.

set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOKE_BIN="$ROOT/packages/browser/build/loke-smoke"  # X8.9: the smoke build, on a throwaway keychain
MOKE_BIN="$ROOT/build/trees/moke/moke"
for b in "$LOKE_BIN" "$MOKE_BIN"; do
  [ -x "$b" ] || { echo "smoke_e2e: $b not built" >&2; exit 1; }
done
. "$ROOT/scripts/lib/fixedports_lock.sh"
trap release_fixedports EXIT INT TERM
acquire_fixedports || { echo "smoke_e2e: could not get the fixed-port lock" >&2; exit 1; }
for port in 11430 11432 11434; do
  if nc -z -G 1 127.0.0.1 "$port" 2>/dev/null; then
    echo "smoke_e2e: SKIPPED — port $port is in use, and this test must own it. Nothing was run." >&2
    exit 0
  fi
done

WORK=$(mktemp -d "${TMPDIR:-/tmp}/loke_e2e.XXXXXX")
PIDS=""
cleanup() {
  for p in $PIDS; do kill "$p" 2>/dev/null; done
  pkill -9 -f "$WORK/" 2>/dev/null
  rm -rf "$WORK"
  release_fixedports
}
trap cleanup EXIT INT TERM

mkdir -p "$WORK/lk/home" "$WORK/mk/home"
( cd "$ROOT/packages/browser" && cp -R pages templates static ooke.toml "$WORK/lk/" )
cp "$LOKE_BIN" "$WORK/lk/loke"
( cd "$ROOT/packages/moke" && cp -R pages templates static ooke.toml "$WORK/mk/" )
cp "$MOKE_BIN" "$WORK/mk/moke"

SEEN="$WORK/model_saw.log"; : > "$SEEN"
QWEN_DIGEST=2bada8a7450677000f678be90653b85d364de7db25eb5ea54136ada5f3933730
LLAMA_DIGEST=365c0bd3c000a25d28ddbf732fe1c6add414de7275464c4e4d1c3b5fcb5d8ad1
FAKE_OLLAMA_DIGESTS="qwen2.5:7b=$QWEN_DIGEST,llama3:latest=$LLAMA_DIGEST" \
  python3 "$ROOT/scripts/lib/fake_ollama.py" "$SEEN" >/dev/null 2>&1 & PIDS="$PIDS $!"
( cd "$WORK/lk" && HOME="$WORK/lk/home" exec "$WORK/lk/loke" > "$WORK/lk.log" 2>&1 ) & PIDS="$PIDS $!"
( cd "$WORK/mk" && HOME="$WORK/mk/home" exec "$WORK/mk/moke" > "$WORK/mk.log" 2>&1 ) & PIDS="$PIDS $!"

for _ in $(seq 1 40); do
  nc -z -G 1 127.0.0.1 11430 2>/dev/null && nc -z -G 1 127.0.0.1 11432 2>/dev/null \
    && nc -z -G 1 127.0.0.1 11434 2>/dev/null && break
  sleep 0.25
done

fail=0
# GA2.5: loke and moke, started from the tree's own ooke.toml, listen on loopback only.
. "$ROOT/scripts/lib/port_owner.sh"
for port in 11430 11432; do
  if assert_loopback_only smoke_e2e "$port"; then
    echo "  ok   port $port listens on loopback only: $(port_bind_addresses "$port" | tr '\n' ' ')(GA2.5)"
  else
    fail=1
  fi
done
# NC1.13: loke issues the session. moke's pages cannot ask loke directly (a foreign Origin is
# refused), so moke's POST /api/session asks on their behalf and hands back loke's id.
E2ESID=$(curl -s -m 20 -X POST -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:11432/api/session \
  | python3 -c 'import json,sys
try:
  d=json.load(sys.stdin); s=d.get("session_id","")
  print(s if d.get("ok") and s.startswith("nc-") and len(s)==35 else "")
except Exception: print("")')
if [ -n "$E2ESID" ] && [ "$(sqlite3 "$WORK/lk/home/.loke/loke.db" "SELECT COUNT() FROM nc_sessions WHERE session_id='$E2ESID'" 2>/dev/null)" = "1" ]; then
  echo "  ok   moke's POST /api/session returned a session loke issued and recorded"
else echo "  FAIL moke did not obtain a session loke issued: '$E2ESID'" >&2; fail=1; fi

EMAIL="e2e.probe.$$@example.com"
OUT=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d "{\"prompt\":\"summarise: contact $EMAIL\",\"session_id\":\"$E2ESID\",\"dataset_name\":\"demo\"}" \
        http://127.0.0.1:11432/api/pipeline)

ok=$(printf '%s' "$OUT" | python3 -c 'import json,sys
try: d=json.load(sys.stdin); print("true" if d.get("ok") else "false"); print(d.get("response") or d.get("error") or "", file=sys.stderr)
except Exception: print("unparseable")' 2>"$WORK/resp.txt")
resp=$(cat "$WORK/resp.txt")

if [ "$ok" = "true" ]; then echo "  ok   moke -> loke -> model -> moke succeeded"
else echo "  FAIL the request did not succeed end to end: $resp" >&2; fail=1; fi

if [ ! -s "$SEEN" ]; then
  echo "  FAIL the model received no request at all" >&2; fail=1
elif grep -q "$EMAIL" "$SEEN"; then
  echo "  FAIL the MODEL received the email address in clear — the privacy filter did not run" >&2; fail=1
else
  echo "  ok   the model saw only: $(grep -o '\[EMAIL_[0-9a-f]*_[0-9]*\]' "$SEEN" | head -1)"
fi

# VM1.6e: the NER layer asks the local model to find entities before anything is forwarded.
# fake_ollama.py logs that request apart ($SEEN.ner): it carries the prompt in clear, by
# design, to a loopback host. Before VM1.6e it was never sent at all.
if grep -qs '^/api/chat ' "$SEEN.ner"; then echo "  ok   the NER layer consulted the local model before the forward"
else echo "  FAIL the NER layer never reached the local model" >&2; fail=1; fi

case "$resp" in
  *"$EMAIL"*) echo "  ok   the user got the email address back, restored" ;;
  *) echo "  FAIL the response did not restore the placeholder: $resp" >&2; fail=1 ;;
esac
# GA1.5: no LLMLingua sidecar is configured here, and this prompt is prose, so nothing is
# optimised; the answer says so and why, and moke's pipeline console carries the same line.
case "$OUT" in
  *'"optimisation":{"method":"none","applied":false,"reason":"llmlingua_not_configured"'*)
    echo "  ok   the answer reports that the prompt was not optimised, and why" ;;
  *) echo "  FAIL the answer does not report the optimiser's outcome: $(printf '%s' "$OUT" | head -c 300)" >&2; fail=1 ;;
esac
case "$OUT" in
  *'"stage":"optimise","status":"skip","detail":"not optimised: llmlingua_not_configured"'*)
    echo "  ok   and moke's pipeline console records it" ;;
  *) echo "  FAIL moke's pipeline console has no optimiser line" >&2; fail=1 ;;
esac

# DA1.7: one disclosure_log row for the dispatch, completed, whose bytes_body is the exact
# octet count of the body the model received (spec acceptance A7), and which holds the
# address in no column (A10).
DB="$WORK/lk/home/.loke/loke.db"
dl() { sqlite3 "$DB" "$1" 2>/dev/null; }
sent_bytes=$(python3 -c 'import sys
for line in open(sys.argv[1],encoding="utf-8"):
    if line.startswith("/api/generate "): print(len(line[len("/api/generate "):].rstrip("\n").encode("utf-8"))); break' "$SEEN")
rows=$(dl "SELECT COUNT() FROM disclosure_log")
if [ "$rows" = "1" ]; then echo "  ok   the dispatch wrote one disclosure record"
else echo "  FAIL expected one disclosure_log row, found '${rows}'" >&2; fail=1; fi
rec=$(dl "SELECT state||' '||bytes_body||' '||custody||' '||custody_check FROM disclosure_log")
if [ -n "$sent_bytes" ] && [ "$rec" = "completed $sent_bytes redacted-data not_run" ]; then
  echo "  ok   its bytes_body ($sent_bytes) is what the model received, and it is completed"
else echo "  FAIL disclosure record '$rec' does not match the $sent_bytes octets the model received" >&2; fail=1; fi
# DA1.5: the savings view reads the same record. One local dispatch, and its bytes.
sv=$(curl -s -m 20 http://127.0.0.1:11430/api/savings)
case "$sv" in
  *"\"dispatches\":1,"*"\"local_dispatches\":1,"*"\"bytes_sent_local\":$sent_bytes,"*)
    echo "  ok   /api/savings reports the dispatch and its $sent_bytes bytes" ;;
  *) echo "  FAIL /api/savings does not report the recorded dispatch: $(printf '%s' "$sv" | head -c 300)" >&2; fail=1 ;;
esac
# DA1.9 (4): the session moke's caller named reaches the record. (3): the model version is the
# digest Ollama listed for the model the row names, measured before transport; header octets,
# jurisdiction and retention are not measured, so NULL, NULL and unknown rather than a guess.
ver=$(dl "SELECT session_id||' '||model_id||' '||model_version||' '||COALESCE(bytes_headers,'NULL')||' '||COALESCE(jurisdiction,'NULL')||' '||retention_class FROM disclosure_log")
case "$ver" in
  "$E2ESID qwen2.5:7b $QWEN_DIGEST NULL NULL unknown"|"$E2ESID llama3:latest $LLAMA_DIGEST NULL NULL unknown")
    echo "  ok   it carries the caller's session and the digest Ollama reported for its model: $ver" ;;
  *) echo "  FAIL the record's session, model version or unmeasured fields are '$ver'" >&2; fail=1 ;;
esac
# DA1.9 (2), spec P2 and G1: the dispatch has exactly one llm_dispatch audit row on its
# correlation id, written with the reserve, and one outcome row after the response.
cid=$(dl "SELECT correlation_id FROM disclosure_log")
pair=$(dl "SELECT (SELECT COUNT() FROM audit_log WHERE correlation_id='$cid' AND event_type='llm_dispatch')||' '||(SELECT COUNT() FROM audit_log WHERE correlation_id='$cid' AND event_type='llm_request')")
if [ -n "$cid" ] && [ "$pair" = "1 1" ]; then echo "  ok   and it joins one llm_dispatch audit row and one outcome row"
else echo "  FAIL the dispatch's audit rows are '$pair' (llm_dispatch, llm_request) for '$cid'" >&2; fail=1; fi
leaked=$(dl "SELECT COUNT() FROM disclosure_log WHERE instr(record_id||correlation_id||request_id||session_id||provider||model_id||endpoint_host||custody||entity_types||detection_layers||fields_disclosed, '$EMAIL')>0")
if [ "$leaked" = "0" ]; then echo "  ok   and it holds the address in no column"
else echo "  FAIL the disclosure record holds the address" >&2; fail=1; fi

# NC1.3: the Insight Lab's proposal path end to end. moke sends loke column NAMES only. The
# prompt is a data-analysis task, which the catalogue can only route to a cloud model at this
# tolerance, and no key is configured here (this test never calls a real provider), so loke
# refuses and moke answers with its heuristic, labelled as such. What is asserted is that the
# request reached loke's router, that no model received anything, and the label.
: > "$SEEN"
refused_before=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='llm_request_refused'")
OUTP=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d '{"num_cols":["revenue","orders","ltv"],"cat_cols":["region"]}' http://127.0.0.1:11432/api/ml/propose)
refused_after=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='llm_request_refused'")
if [ "$refused_after" -gt "$refused_before" ]; then echo "  ok   the Insight Lab's proposal request reaches loke's router"
else echo "  FAIL the proposal request never reached loke ($refused_before -> $refused_after refusals)" >&2; fail=1; fi
case "$OUTP" in
  *'"source":"heuristic"'*'"kind":"kmeans"'*) echo "  ok   and with no model available the proposals are labelled heuristic, not passed off as a model's" ;;
  *) echo "  FAIL unexpected proposal response: $(printf '%s' "$OUTP" | head -c 200)" >&2; fail=1 ;;
esac
if [ -s "$SEEN" ]; then echo "  FAIL a model received a proposal request that should have been refused" >&2; fail=1
else echo "  ok   and no model received anything"; fi
# VM1.6f: the router's intent classifier now reaches the local model when its keywords are
# unsure (it sent nothing before, T-48). fake_ollama.py logs that apart ($SEEN.intent).
if grep -qs '^/api/chat ' "$SEEN.intent"; then echo "  ok   the router's intent classifier consulted the local model, apart from any forward"
else echo "  FAIL the intent classifier never reached the local model" >&2; fail=1; fi

# F5.12: when the routed model is not installed, loke must refuse and name what IS installed,
# rather than send a request Ollama will reject. Restart the fake with a list that does
# not contain the routed model.
pkill -f "scripts/lib/fake_ollama.py $SEEN" 2>/dev/null; sleep 0.5
: > "$SEEN"
FAKE_OLLAMA_MODELS="llama3:latest" python3 "$ROOT/scripts/lib/fake_ollama.py" "$SEEN" >/dev/null 2>&1 & PIDS="$PIDS $!"
for _ in $(seq 1 20); do nc -z -G 1 127.0.0.1 11434 2>/dev/null && break; sleep 0.25; done
OUT2=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d "{\"fallback_reason\":\"task_requires_prose\",\"fallback_selected_by\":\"user\",\"text\":\"summarise: contact $EMAIL\"}" http://127.0.0.1:11430/api/pipeline)
case "$OUT2" in
  *model_not_installed*llama3:latest*|*llama3:latest*model_not_installed*)
    echo "  ok   a routed model that is not installed is refused, naming what is installed" ;;
  *) echo "  FAIL uninstalled routed model was not refused clearly: $(printf '%s' "$OUT2" | head -c 200)" >&2; fail=1 ;;
esac
if [ -s "$SEEN" ]; then echo "  FAIL a request was sent for a model that is not installed" >&2; fail=1; fi
rows_after=$(dl "SELECT COUNT() FROM disclosure_log")

# F5.12: when an installed catalogue model fits, the router chooses IT rather than a
# catalogue default that is not installed. A chat request has two local candidates,
# qwen2.5:7b (the default) and gemma3:4b; only gemma3:4b is listed.
pkill -f "scripts/lib/fake_ollama.py $SEEN" 2>/dev/null; sleep 0.5
: > "$SEEN"
FAKE_OLLAMA_MODELS="gemma3:4b" python3 "$ROOT/scripts/lib/fake_ollama.py" "$SEEN" >/dev/null 2>&1 & PIDS="$PIDS $!"
for _ in $(seq 1 20); do nc -z -G 1 127.0.0.1 11434 2>/dev/null && break; sleep 0.25; done
OUT3=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d "{\"fallback_reason\":\"task_requires_prose\",\"fallback_selected_by\":\"user\",\"text\":\"hello there, please write to $EMAIL\"}" http://127.0.0.1:11430/api/pipeline)
case "$OUT3" in
  *'"ok":true'*'"model":"gemma3:4b"'*) echo "  ok   the router chose the installed gemma3:4b, and the request was answered" ;;
  *) echo "  FAIL the installed model was not chosen: $(printf '%s' "$OUT3" | head -c 200)" >&2; fail=1 ;;
esac
if grep -q '^/api/generate .*"model": *"gemma3:4b"' "$SEEN"; then echo "  ok   and the model received the request under that name"
else echo "  FAIL the model did not receive a request for gemma3:4b" >&2; fail=1; fi
# DA1.5: the answer carries its own disclosure, and its bytes are what the model received.
g_bytes=$(python3 -c 'import sys
for line in open(sys.argv[1],encoding="utf-8"):
    if line.startswith("/api/generate "): print(len(line[len("/api/generate "):].rstrip("\n").encode("utf-8"))); break' "$SEEN")
case "$OUT3" in
  *"\"disclosure\":{\"bytes_body\":$g_bytes,\"destination\":\"local\""*) echo "  ok   and the answer reports its own disclosure: $g_bytes bytes to a local model" ;;
  *) echo "  FAIL the answer does not report its disclosure ($g_bytes bytes sent): $(printf '%s' "$OUT3" | head -c 300)" >&2; fail=1 ;;
esac

# NC1.8: the answer names its custody and what the fallback does not protect, and the
# disclosure record carries the selection.
case "$OUT3" in
  *'"custody":"redacted-data","fallback_reason":"task_requires_prose","fallback_selected_by":"user","residual_risk":"'*)
    echo "  ok   and it names its custody, the fallback selection and the residual risk" ;;
  *) echo "  FAIL the answer does not state its custody and residual risk: $(printf '%s' "$OUT3" | head -c 300)" >&2; fail=1 ;;
esac
sel=$(dl "SELECT fallback_reason||'/'||fallback_selected_by FROM disclosure_log ORDER BY occurred_at DESC, rowid DESC LIMIT 1")
if [ "$sel" = "task_requires_prose/user" ]; then echo "  ok   and the disclosure record carries the fallback selection"
else echo "  FAIL the disclosure record's fallback selection is '$sel'" >&2; fail=1; fi
# MK6.13: a multi-line prompt reaches the model as strict JSON, with its newlines, tab and
# quotes intact, and a multi-line answer comes back as strict JSON, restored and intact.
# The fake decodes every body as Ollama does (Go's encoding/json refuses a raw control
# character in a string: measured, Ollama 0.22.0 answers 400) and answers a multi-line reply.
# Before MK6.13 the prompt was read with json.str, which turns \n into the letter n (T-47),
# and the body was built with json.enc, which leaves a raw newline in place.
pkill -f "scripts/lib/fake_ollama.py $SEEN" 2>/dev/null; sleep 0.5
: > "$SEEN"; rm -f "$SEEN.bodies"
FAKE_OLLAMA_MULTILINE=1 FAKE_OLLAMA_MODELS="gemma3:4b" python3 "$ROOT/scripts/lib/fake_ollama.py" "$SEEN" >/dev/null 2>&1 & PIDS="$PIDS $!"
for _ in $(seq 1 20); do nc -z -G 1 127.0.0.1 11434 2>/dev/null && break; sleep 0.25; done
OUTML=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d "{\"fallback_reason\":\"task_requires_prose\",\"fallback_selected_by\":\"user\",\"text\":\"hello there,\\nplease write to $EMAIL\\n\\tand say \\\"thanks\\\"\"}" http://127.0.0.1:11430/api/pipeline)
mlprompt=$(python3 -c 'import json,sys
try: rows=[json.loads(l) for l in open(sys.argv[1],encoding="utf-8")]
except OSError: rows=[]
gen=[r[2] for r in rows if r[1]=="/api/generate"]
if not gen: print("no /api/generate request reached the model"); sys.exit()
try: p=json.loads(gen[-1])["prompt"]
except ValueError as e: print("not strict JSON: %s"%e); sys.exit()
head="hello there,\nplease write to ["; tail="]\n\tand say \"thanks\""
if sys.argv[2] in p: print("the address arrived in clear")
elif p.startswith(head) and p.endswith(tail): print("ok")
else: print("prompt differs: %r"%p)' "$SEEN.bodies" "$EMAIL" 2>&1)
if [ "$mlprompt" = "ok" ]; then echo "  ok   a multi-line prompt reached the model as strict JSON, newlines, tab and quotes intact, address replaced"
else echo "  FAIL the multi-line prompt did not reach the model intact: $mlprompt" >&2; fail=1; fi
mlanswer=$(printf '%s' "$OUTML" | python3 -c 'import json,sys
try: r=json.loads(sys.stdin.read())
except ValueError as e: print("not strict JSON: %s"%e); sys.exit()
want="Summary:\n\tthe user asked to contact \"%s\"."%sys.argv[1]
print("ok" if r.get("response")==want else "response differs: %r"%(r.get("response"),))' "$EMAIL" 2>&1)
if [ "$mlanswer" = "ok" ]; then echo "  ok   and the multi-line answer came back as strict JSON, restored, newline, tab and quotes intact"
else echo "  FAIL the multi-line answer: $mlanswer: $(printf '%s' "$OUTML" | head -c 300)" >&2; fail=1; fi
pkill -f "scripts/lib/fake_ollama.py $SEEN" 2>/dev/null; sleep 0.5
FAKE_OLLAMA_MODELS="gemma3:4b" python3 "$ROOT/scripts/lib/fake_ollama.py" "$SEEN" >/dev/null 2>&1 & PIDS="$PIDS $!"
for _ in $(seq 1 20); do nc -z -G 1 127.0.0.1 11434 2>/dev/null && break; sleep 0.25; done
# A request that does not select the fallback is refused before anything is scanned or sent.
: > "$SEEN"
rows_unsel=$(dl "SELECT COUNT() FROM disclosure_log")
OUTU=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d "{\"text\":\"hello there, please write to $EMAIL\"}" http://127.0.0.1:11430/api/pipeline)
case "$OUTU" in
  *'"fallback_unselected":true'*'"no_custody":"/api/artifact"'*) echo "  ok   an unselected fallback is refused and pointed at the no-custody path" ;;
  *) echo "  FAIL an unselected fallback was not refused: $(printf '%s' "$OUTU" | head -c 200)" >&2; fail=1 ;;
esac
if [ -s "$SEEN" ]; then echo "  FAIL the model received an unselected fallback request" >&2; fail=1; fi
if [ "$(dl "SELECT COUNT() FROM disclosure_log")" = "$rows_unsel" ]; then echo "  ok   and it wrote no disclosure record"
else echo "  FAIL an unselected fallback wrote a disclosure record" >&2; fail=1; fi
# DA1.9 (4): a session id that is not a plain identifier is refused before anything is sent,
# so an address cannot reach the record through it.
OUTS=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d "{\"fallback_reason\":\"task_requires_prose\",\"fallback_selected_by\":\"user\",\"session_id\":\"$EMAIL\",\"text\":\"hello there\"}" http://127.0.0.1:11430/api/pipeline)
case "$OUTS" in
  *'"session_invalid":true'*) echo "  ok   a session id that is not a plain identifier is refused" ;;
  *) echo "  FAIL an address as session id was not refused: $(printf '%s' "$OUTS" | head -c 200)" >&2; fail=1 ;;
esac
if [ -s "$SEEN" ] || [ "$(dl "SELECT COUNT() FROM disclosure_log")" != "$rows_unsel" ]; then
  echo "  FAIL a request with an invalid session id reached the model or wrote a record" >&2; fail=1
else echo "  ok   and nothing was sent or recorded"; fi
# NC1.13: a well-formed id loke did not issue is refused too, directly and through moke, and
# nothing is sent or recorded under it.
CODEF=$(curl -s -m 40 -o "$WORK/forged" -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
        -d '{"fallback_reason":"task_requires_prose","fallback_selected_by":"user","session_id":"e2e","text":"hello there"}' http://127.0.0.1:11430/api/pipeline)
case "$CODEF $(cat "$WORK/forged")" in
  '400 {"ok":false,"refusal":"session_unissued","error":"session_id was not issued by loke; POST /api/session issues one (NC1.13)"}') echo "  ok   a caller-chosen session id (as DA1.9 accepted) is refused as unissued" ;;
  *) echo "  FAIL a caller-chosen session id was not refused: $CODEF $(head -c 200 "$WORK/forged")" >&2; fail=1 ;;
esac
OUTM=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d '{"prompt":"hello there","session_id":"nc-0123456789abcdef0123456789abcdef"}' http://127.0.0.1:11432/api/pipeline)
case "$OUTM" in
  '{"ok":false,"refusal":"session_unissued"'*) echo "  ok   moke's pipeline passes loke's refusal back for a session loke never issued" ;;
  *) echo "  FAIL moke's pipeline with a session loke never issued: $(printf '%s' "$OUTM" | head -c 200)" >&2; fail=1 ;;
esac
if [ -s "$SEEN" ] || [ "$(dl "SELECT COUNT() FROM disclosure_log")" != "$rows_unsel" ]; then
  echo "  FAIL a request with an unissued session id reached the model or wrote a record" >&2; fail=1
else echo "  ok   and nothing was sent or recorded under either"; fi

# GA5.26: a request carrying restricted data is HELD for approval, not forwarded. The input is
# a card number: core.privacy.pipeline.maxsensitivity classifies CREDIT_CARD as RESTRICTED,
# core.governance.policy.classifyrisk makes RESTRICTED high risk, and evaluate answers
# require-approval for high risk over RESTRICTED. The request is re-sent with the approval id
# before approval, forged, after approval, for another text, and a second time; only the
# approved re-send of the same request reaches the model, once.
: > "$SEEN"
CARD="4111 1111 1111 1111"
CARDTEXT="please check card $CARD against the order"
rows_ap=$(dl "SELECT COUNT() FROM disclosure_log")
pipe_post() {  # $1 text, $2 approval id or ""; sets CODE and BODY
  local out aidf=""
  [ -n "$2" ] && aidf=",\"approval_id\":\"$2\""
  out=$(curl -s -m 40 -w '\n%{http_code}' -X POST -H 'Content-Type: application/json' \
          -d "{\"fallback_reason\":\"user_choice\",\"fallback_selected_by\":\"user\",\"text\":\"$1\"$aidf}" \
          http://127.0.0.1:11430/api/pipeline)
  CODE=${out##*$'\n'}; BODY=${out%$'\n'*}
}
approve_post() {  # $1 approval id, $2 decision; sets CODE and BODY
  local out
  out=$(curl -s -m 20 -w '\n%{http_code}' -X POST -H 'Content-Type: application/json' \
          -d "{\"approval_id\":\"$1\",\"decision\":\"$2\"}" http://127.0.0.1:11430/api/approve)
  CODE=${out##*$'\n'}; BODY=${out%$'\n'*}
}
health_get() {  # sets CODE and BODY from GET /api/health
  local out
  out=$(curl -s -m 20 -w '\n%{http_code}' http://127.0.0.1:11430/api/health)
  CODE=${out##*$'\n'}; BODY=${out%$'\n'*}
}
judge() {  # $1 label, $2 expected status, $3 substring the body must contain
  if [ "$CODE" = "$2" ] && [[ "$BODY" == *"$3"* ]]; then echo "  ok   $1 [$CODE]"
  else echo "  FAIL $1: got [$CODE] $(printf '%s' "$BODY" | head -c 300), expected [$2] containing $3" >&2; fail=1; fi
}
# F3b.10: BODY's per-layer summary (privacy_layers, consensus, vetoed_by) is present and holds
# neither the value $1 nor its sha256. The rest of a successful body holds the value on
# purpose: the answer is restored for the user.
layers_clean() {
  if printf '%s' "$BODY" | python3 -c 'import hashlib,json,sys
v=sys.argv[1]; d=json.load(sys.stdin)
part=json.dumps({k:d.get(k) for k in ("privacy_layers","consensus","vetoed_by")})
ok=bool(d.get("privacy_layers")) and v not in part and hashlib.sha256(v.encode()).hexdigest() not in part
sys.exit(0 if ok else 1)' "$1" 2>/dev/null; then echo "  ok   and that summary holds neither the value nor its sha256"
  else echo "  FAIL the per-layer summary is missing, or holds the value or its hash: $(printf '%s' "$BODY" | head -c 300)" >&2; fail=1; fi
}
pipe_post "$CARDTEXT" ""
judge "a restricted request is held for approval, not forwarded" 409 '"approval_required":true'
AID=$(printf '%s' "$BODY" | python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("approval_id",""))
except Exception: print("")')
if [[ "$AID" =~ ^[0-9a-f]{32}$ ]]; then echo "  ok   and it carries a 32-hex approval id"
else echo "  FAIL the held response carries no usable approval id: '$AID'" >&2; fail=1; fi
if [[ "$BODY" == *'"sensitivity":"restricted"'* ]] && [[ "$BODY" == *'"entity_types":"'*credit_card* || "$BODY" == *'"entity_types":"'*CREDIT_CARD* ]]; then
  echo "  ok   and it names the sensitivity and the entity type"
else echo "  FAIL the held response does not name the sensitivity and entity type: $(printf '%s' "$BODY" | head -c 300)" >&2; fail=1; fi
case "$BODY" in *"$CARD"*|*4111*) echo "  FAIL the held response echoes the card number" >&2; fail=1 ;; esac
if [ -s "$SEEN" ]; then echo "  FAIL the model received a request that was held for approval" >&2; fail=1
else echo "  ok   and nothing reached the model"; fi
if [ "$(dl "SELECT COUNT() FROM disclosure_log")" = "$rows_ap" ]; then echo "  ok   and it wrote no disclosure record"
else echo "  FAIL a held request wrote a disclosure record" >&2; fail=1; fi
if [ "$(dl "SELECT COUNT() FROM audit_log WHERE event_type='policy_require_approval'")" -ge 1 ] \
   && [ "$(dl "SELECT approval_outcome FROM decision_trace WHERE outcome='policy_require_approval' ORDER BY created_at_ms DESC, rowid DESC LIMIT 1")" = "held_pending" ]; then
  echo "  ok   the hold is audited as policy_require_approval and traced as held_pending"
else echo "  FAIL the hold is not in the audit trail and decision trace" >&2; fail=1; fi
if [ "$(dl "SELECT state FROM approval_requests WHERE approval_id='$AID'")" = "pending" ] \
   && [ "$(dl "SELECT COUNT() FROM approval_requests WHERE instr(approval_id||binding||state, '4111')>0 OR instr(approval_id||binding||state, 'check')>0")" = "0" ]; then
  echo "  ok   the approval is stored pending, with no text and no card number"
else echo "  FAIL the stored approval is not pending, or holds text" >&2; fail=1; fi

pipe_post "$CARDTEXT" "$AID"
judge "re-sent before approval, it is refused" 403 '"approval_refusal":"not_approved"'
pipe_post "$CARDTEXT" "0123456789abcdef0123456789abcdef"
judge "re-sent with a forged id, it is refused" 403 '"approval_refusal":"unknown"'
approve_post "$AID" approve
judge "the user approves it through /api/approve" 200 '"action":"approved"'
approve_post "$AID" approve
judge "approving it twice changes nothing" 409 '"reason":"already_approved"'
pipe_post "please check card $CARD against the invoice" "$AID"
judge "the approval does not let a different request through" 403 '"approval_refusal":"mismatch"'
if [ -s "$SEEN" ]; then echo "  FAIL the model received a request before a valid approval was spent" >&2; fail=1
else echo "  ok   and none of those reached the model"; fi

pipe_post "$CARDTEXT" "$AID"
judge "the approved request, re-sent with its id, is answered" 200 '"ok":true'
case "$BODY" in
  *"$CARD"*) echo "  ok   and the user gets the card number back, restored" ;;
  *) echo "  FAIL the approved answer was not restored: $(printf '%s' "$BODY" | head -c 300)" >&2; fail=1 ;;
esac
if grep -q '^/api/generate .*\[CREDIT_CARD_[0-9a-f]*_1\]' "$SEEN" && ! grep -q "$CARD" "$SEEN"; then
  echo "  ok   the model received it once, anonymised"
else echo "  FAIL the model did not receive the approved request anonymised" >&2; fail=1; fi
if [ "$(dl "SELECT approval_outcome FROM decision_trace WHERE outcome='llm_request' ORDER BY created_at_ms DESC, rowid DESC LIMIT 1")" = "approved" ]; then
  echo "  ok   and it is traced as approved"
else echo "  FAIL the forwarded request is not traced as approved" >&2; fail=1; fi
: > "$SEEN"
pipe_post "$CARDTEXT" "$AID"
judge "the same approval used a second time is refused" 403 '"approval_refusal":"already_used"'
if [ -s "$SEEN" ]; then echo "  FAIL a reused approval reached the model" >&2; fail=1; fi

pipe_post "$CARDTEXT" ""
AID2=$(printf '%s' "$BODY" | python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("approval_id",""))
except Exception: print("")')
approve_post "$AID2" approve
sqlite3 "$DB" "UPDATE approval_requests SET expires_at_ms=1 WHERE approval_id='$AID2'"
pipe_post "$CARDTEXT" "$AID2"
judge "an expired approval is refused" 403 '"approval_refusal":"expired"'
pipe_post "$CARDTEXT" ""
AID3=$(printf '%s' "$BODY" | python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("approval_id",""))
except Exception: print("")')
approve_post "$AID3" decline
judge "the user can decline instead" 200 '"action":"declined"'
pipe_post "$CARDTEXT" "$AID3"
judge "and a declined approval is refused" 403 '"approval_refusal":"declined"'
if [ -s "$SEEN" ]; then echo "  FAIL an expired or declined approval reached the model" >&2; fail=1; fi

# DA1.9 follow-up: overlapping requests. Each server worker has its own connection to loke.db,
# and without a busy timeout a reserve that met another worker's lock failed at once, so the
# request was refused with 503 ("the disclosure record could not be written"). Measured: four
# of eight concurrent requests. smoke_ui's cancel-then-send checks overlap two requests, which
# is why it failed intermittently. Every request here carries an address, so none can be a
# cache hit, and all must be dispatched and recorded in both tables. With the timeout set
# only after openstore's liveness check, the check itself still failed now and then (a
# completion went missing in 1 of 6); that shows as "could not be opened" in loke's log.
CONC=12
disp_before=$(dl "SELECT COUNT() FROM disclosure_log WHERE state='completed'")
aud_before=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='llm_dispatch'")
for i in $(seq 1 $CONC); do
  curl -s -m 60 -o "$WORK/conc$i" -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
    -d "{\"fallback_reason\":\"task_requires_prose\",\"fallback_selected_by\":\"user\",\"text\":\"hello there, please write to $EMAIL about item $i\"}" \
    http://127.0.0.1:11430/api/pipeline > "$WORK/conccode$i" & CPIDS="${CPIDS:-} $!"
done
for p in $CPIDS; do wait "$p"; done
codes=$(cat "$WORK"/conccode* | tr -d '\n')
if [ "$codes" = "$(printf '200%.0s' $(seq 1 $CONC))" ]; then echo "  ok   $CONC overlapping requests are all answered"
else echo "  FAIL overlapping requests answered $codes: $(grep -h -o '"error":"[^"]*"' "$WORK"/conc[0-9]* | sort | uniq -c | head -3)" >&2; fail=1; fi
disp_after=$(dl "SELECT COUNT() FROM disclosure_log WHERE state='completed'")
aud_after=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='llm_dispatch'")
if [ $((disp_after - disp_before)) -eq $CONC ] && [ $((aud_after - aud_before)) -eq $CONC ]; then
  echo "  ok   and each wrote its completed disclosure record and its llm_dispatch audit row"
else echo "  FAIL overlapping requests wrote $((disp_after - disp_before)) completed records and $((aud_after - aud_before)) llm_dispatch rows, not $CONC" >&2; fail=1; fi
opened=$(grep -c "the database could not be opened" "$WORK/lk/home/.loke/loke.log" 2>/dev/null)
if [ "${opened:-0}" = "0" ]; then echo "  ok   and no request found the database locked when it opened it"
else echo "  FAIL loke logged 'the database could not be opened' $opened time(s): a connection met a lock with no busy timeout" >&2; fail=1; fi

# NC1.12: the no-custody dispatch, over real HTTP. A request that carries its dataset
# (headers and rows, which stay on this machine) is tried no-custody first. loke checks the
# exact body it would send against every cell (spec C2), and only a body holding none is sent
# and recorded no-custody with custody_check sentinel_pass. The dataset has a planted sentinel.
NCSENT="ZQ-SENTINEL-$$"
NCDATA="\"dataset_name\":\"accounts\",\"headers\":[\"customer\",\"region\",\"plan\"],\"rows\":[[\"$NCSENT\",\"northern\",\"gold\"],[\"Harriet Oyelaran\",\"southern\",\"silver\"]]"
NCPROF="DATASET: accounts | ROWS: 2 | COLS: 3\\nCOLS: customer(text,nulls=0%,distinct=2,unique) region(text,nulls=0%,distinct=2,low) plan(text,nulls=0%,distinct=2,low)"
nc_seen_clean() {  # every cell of at least 4 bytes is absent from what the model received
  for v in "$NCSENT" "Harriet Oyelaran" northern southern gold silver; do
    grep -qi -- "$v" "$SEEN" && return 1
  done
  return 0
}
nc_last() { dl "SELECT $1 FROM disclosure_log WHERE correlation_id LIKE '%-nc' ORDER BY rowid DESC LIMIT 1"; }
: > "$SEEN"
rows_nc=$(dl "SELECT COUNT() FROM disclosure_log")
NCSID=$(curl -s -m 20 -X POST -d '{}' http://127.0.0.1:11430/api/session | python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("session_id",""))
except Exception: print("")')
OUTN=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d "{$NCDATA,\"profile\":\"$NCPROF\",\"text\":\"$NCPROF\\n\\nWhich region has the most customers?\",\"session_id\":\"$NCSID\"}" http://127.0.0.1:11430/api/pipeline)
case "$OUTN" in
  *'"ok":true,"custody":"no-custody","custody_check":"sentinel_pass"'*) echo "  ok   a profile and a question with the dataset attached are answered no-custody, with no fallback selected" ;;
  *) echo "  FAIL the no-custody request was not answered no-custody: $(printf '%s' "$OUTN" | head -c 300)" >&2; fail=1 ;;
esac
if grep -q '^/api/generate .*Which region has the most customers' "$SEEN" && nc_seen_clean; then
  echo "  ok   the model received the profile and question, and no cell of the dataset (the sentinel included)"
else echo "  FAIL the model did not receive the question, or received a value from the dataset" >&2; fail=1; fi
nc_bytes=$(python3 -c 'import sys
for line in open(sys.argv[1],encoding="utf-8"):
    if line.startswith("/api/generate "): print(len(line[len("/api/generate "):].rstrip("\n").encode("utf-8"))); break' "$SEEN")
ncrec=$(nc_last "custody||' '||custody_check||' '||state||' '||provider_class||' '||bytes_body||' '||session_id||' '||real_values_included")
if [ -n "$nc_bytes" ] && [ -n "$NCSID" ] && [ "$ncrec" = "no-custody sentinel_pass completed local $nc_bytes $NCSID 0" ]; then
  echo "  ok   its disclosure row: $ncrec (bytes_body is what the model received)"
else echo "  FAIL the no-custody disclosure row is '$ncrec' for $nc_bytes octets received" >&2; fail=1; fi
if [ "$(dl "SELECT COUNT() FROM disclosure_log")" = "$((rows_nc + 1))" ]; then echo "  ok   and it is the only row the request wrote: the fallback was not taken"
else echo "  FAIL the no-custody request wrote $(( $(dl "SELECT COUNT() FROM disclosure_log") - rows_nc )) rows" >&2; fail=1; fi

# A value from the dataset in the question: refused as sentinel_fail, recorded raw, nothing sent.
: > "$SEEN"
CODE=$(curl -s -m 40 -o "$WORK/ncfail" -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
        -d "{$NCDATA,\"profile\":\"$NCPROF\",\"text\":\"$NCPROF\\n\\nWhy is $NCSENT on the gold plan?\"}" http://127.0.0.1:11430/api/pipeline)
BODY=$(cat "$WORK/ncfail")
case "$CODE $BODY" in
  "422 "*'"refusal":"sentinel_fail"'*'"fallback_unselected":true'*) echo "  ok   a body holding a dataset value is refused as sentinel_fail (422), and no fallback is taken unselected" ;;
  *) echo "  FAIL a body holding a dataset value was not refused: $CODE $(printf '%s' "$BODY" | head -c 300)" >&2; fail=1 ;;
esac
if grep -q '^/api/generate' "$SEEN"; then echo "  FAIL the refused body reached the model" >&2; fail=1
else echo "  ok   and nothing reached the model"; fi
ncrec=$(nc_last "custody||' '||custody_check||' '||state||' '||outcome||' '||bytes_body")
if [ "$ncrec" = "raw sentinel_fail failed rejected_locally 0" ]; then echo "  ok   its disclosure row: $ncrec"
else echo "  FAIL the refused dispatch's row is '$ncrec'" >&2; fail=1; fi

# The same with the fallback selected: no-custody is refused first, then the fallback runs,
# and each is recorded as what it was.
: > "$SEEN"
OUTF=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d "{$NCDATA,\"profile\":\"$NCPROF\",\"text\":\"$NCPROF\\n\\nWhy is $NCSENT on the gold plan?\",\"fallback_reason\":\"task_requires_prose\",\"fallback_selected_by\":\"user\"}" http://127.0.0.1:11430/api/pipeline)
fbrec=$(dl "SELECT custody||' '||fallback_reason FROM disclosure_log ORDER BY rowid DESC LIMIT 1")
ncrec=$(nc_last "custody_check")
case "$OUTF" in
  *'"ok":true'*'"custody":"redacted-data"'*)
    if [ "$fbrec" = "redacted-data task_requires_prose" ] && [ "$ncrec" = "sentinel_fail" ]; then
      echo "  ok   with the fallback selected, the no-custody refusal is recorded and then the fallback is taken, recorded as redacted-data"
    else echo "  FAIL the fallback's records are '$fbrec' after a no-custody check of '$ncrec'" >&2; fail=1; fi ;;
  *) echo "  FAIL the selected fallback did not run after the no-custody refusal: $(printf '%s' "$OUTF" | head -c 300)" >&2; fail=1 ;;
esac

# A cloud route is refused, stating the real reason (a product decision not yet taken, F5.11d;
# it used to cite T-58, which toke 3.1.0 fixed), and nothing is sent.
: > "$SEEN"
CODE=$(curl -s -m 40 -o "$WORK/nccloud" -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
        -d "{$NCDATA,\"provider\":\"anthropic\",\"text\":\"Which region has the most customers?\"}" http://127.0.0.1:11430/api/pipeline)
case "$CODE $(cat "$WORK/nccloud")" in
  "403 "*'"refusal":"cloud_route_refused"'*T-58*) echo "  FAIL the cloud no-custody refusal still cites T-58, which toke 3.1.0 fixed (F5.11d)" >&2; fail=1 ;;
  "403 "*'"refusal":"cloud_route_refused"'*'a product decision not yet taken'*) echo "  ok   a no-custody request for a cloud provider is refused (403), stating that cloud no-custody is a product decision not yet taken" ;;
  *) echo "  FAIL a cloud no-custody route was not refused: $CODE $(head -c 300 "$WORK/nccloud")" >&2; fail=1 ;;
esac
if grep -q '^/api/generate' "$SEEN"; then echo "  FAIL the cloud-routed request reached a model" >&2; fail=1
else echo "  ok   and nothing was sent"; fi

# moke's Insight Lab proposal, with the loaded dataset: moke sends column names only, and loke
# dispatches it no-custody rather than to the fallback.
: > "$SEEN"
nc_before=$(dl "SELECT COUNT() FROM disclosure_log WHERE custody='no-custody'")
OUTP2=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d "{\"num_cols\":[],\"cat_cols\":[\"region\",\"plan\"],$NCDATA}" http://127.0.0.1:11432/api/ml/propose)
nc_after=$(dl "SELECT COUNT() FROM disclosure_log WHERE custody='no-custody'")
if [ "$nc_after" = "$((nc_before + 1))" ] && grep -q '^/api/generate' "$SEEN" && nc_seen_clean; then
  echo "  ok   the Insight Lab's proposal request is dispatched no-custody, and the model received no cell"
else echo "  FAIL the proposal request was not dispatched no-custody ($nc_before -> $nc_after rows): $(printf '%s' "$OUTP2" | head -c 200)" >&2; fail=1; fi

# T10.1: with the per-provider kill switch engaged for ollama, the same request is refused
# with the fallback message and nothing reaches the model. The row is written as
# killswitch.engageprovider writes it.
: > "$SEEN"
sqlite3 "$DB" "INSERT OR REPLACE INTO settings (key,value,value_type,namespace,updated_at) VALUES ('governance.kill_switch.provider.ollama','true','bool','governance',datetime('now'))"
OUT4=$(curl -s -m 40 -X POST -H 'Content-Type: application/json' \
        -d "{\"fallback_reason\":\"task_requires_prose\",\"fallback_selected_by\":\"user\",\"text\":\"hello there, please write to $EMAIL\"}" http://127.0.0.1:11430/api/pipeline)
case "$OUT4" in
  *'"provider_blocked":true'*) echo "  ok   with ollama switched off, the request is refused with the fallback message" ;;
  *) echo "  FAIL a switched-off provider was not refused: $(printf '%s' "$OUT4" | head -c 200)" >&2; fail=1 ;;
esac
if grep -q '^/api/generate' "$SEEN"; then echo "  FAIL a request reached the switched-off provider" >&2; fail=1
else echo "  ok   and nothing reached the model"; fi
if [ -n "$rows" ] && [ "$rows_after" = "$rows" ]; then
  echo "  ok   and the refusal, which sent nothing, wrote no disclosure record"
else echo "  FAIL disclosure_log went from '${rows}' to '${rows_after}' rows across a refused request" >&2; fail=1; fi

# G1.6: the per-use-case switch, engaged through the real CLI against the running server's
# database. ollama is switched back on first, so only the use-case switch can refuse. The
# request is refused before it is scanned: neither the model nor the NER layer is asked.
sqlite3 "$DB" "UPDATE settings SET value='false' WHERE key='governance.kill_switch.provider.ollama'"
CLI_BIN="$ROOT/build/trees/loke-cli/loke-cli"
if [ ! -x "$CLI_BIN" ]; then echo "  FAIL $CLI_BIN not built (scripts/build_trees.sh loke-cli)" >&2; fail=1
else
  if HOME="$WORK/lk/home" "$CLI_BIN" kill-switch on --use-case browser-chat >/dev/null 2>&1; then
    echo "  ok   loke kill-switch on --use-case browser-chat succeeds"
  else echo "  FAIL loke kill-switch on --use-case browser-chat exited non-zero" >&2; fail=1; fi
  # GA5.32: the refusal is audited on a request id of its own, which its decision trace
  # shares, not on 'use_case:browser-chat'. Counted across the request, since the
  # provider refusal above may have written one too.
  UCQ="SELECT COUNT() FROM audit_log a WHERE a.event_type='kill_switch_refused' AND a.use_case='browser-chat' AND EXISTS (SELECT 1 FROM decision_trace d WHERE d.correlation_id=a.correlation_id AND d.outcome='kill_switch_refused')"
  ucbefore=$(dl "$UCQ")
  : > "$SEEN"; : > "$SEEN.ner"
  pipe_post "hello there, please write to $EMAIL" ""
  judge "with the browser-chat use case switched off, the request is refused" 403 '"kill_switch_scope":"use_case"'
  judge "with a message that names the use case" 403 'The browser-chat use case is switched off by the kill switch'
  if [ -s "$SEEN" ] || grep -qs . "$SEEN.ner"; then echo "  FAIL a request for a switched-off use case reached a model" >&2; fail=1
  else echo "  ok   and nothing reached the model, not even the NER layer"; fi
  ucaud=$(( $(dl "$UCQ") - ucbefore ))
  ucset=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='kill_switch_engaged' AND use_case='browser-chat'")
  if [ "$ucaud" = "1" ] && [ "$ucset" = "1" ]; then echo "  ok   the switch and the refusal are each in the audit trail, the refusal on its own request id (GA5.32)"
  else echo "  FAIL audit rows for the use-case switch: engaged '$ucset', refused '$ucaud', expected 1 and 1" >&2; fail=1; fi
  HOME="$WORK/lk/home" "$CLI_BIN" kill-switch off --use-case browser-chat >/dev/null 2>&1
  pipe_post "hello there, please write to $EMAIL" ""
  judge "released, the same request is answered again" 200 '"ok":true'
  # G1.6 (2026-12-23): the organisation's kill switch, in loke.policy.json (read per check).
  # It refuses with nothing sent, a local `loke kill-switch off` does not lift it (and says
  # so), its engagement is audited as policy-sourced, and removing the file releases it.
  KSPOLICY="$WORK/lk/home/.loke/loke.policy.json"
  if [ -e "$KSPOLICY" ]; then echo "  FAIL a loke.policy.json already exists in the throwaway HOME; the G1.6 check would not own it" >&2; fail=1
  else
    printf '{"kill_switch":{"use_cases":["browser-chat"]}}\n' > "$KSPOLICY"
    : > "$SEEN"; : > "$SEEN.ner"
    pipe_post "hello there, please write to $EMAIL" ""
    judge "G1.6: with the organisation policy switching off browser-chat, the request is refused, naming the policy" 403 'The organisation policy loke.policy.json switches off the browser-chat use case'
    if [ -s "$SEEN" ] || grep -qs . "$SEEN.ner"; then echo "  FAIL G1.6: a request the policy switched off reached a model" >&2; fail=1
    else echo "  ok   G1.6: and nothing reached the model, not even the NER layer"; fi
    KSOFF=$(HOME="$WORK/lk/home" "$CLI_BIN" kill-switch off --use-case browser-chat 2>&1)
    case "$KSOFF" in
      *"organisation policy still switches this off"*) echo "  ok   G1.6: loke kill-switch off says the policy still holds the switch" ;;
      *) echo "  FAIL G1.6: loke kill-switch off did not say the policy still holds: $KSOFF" >&2; fail=1 ;;
    esac
    pipe_post "hello there, please write to $EMAIL" ""
    judge "G1.6: after a local release the policy still refuses" 403 'switches off the browser-chat use case'
    polaud=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='kill_switch_engaged' AND use_case='browser-chat' AND correlation_id='policy_use_case:browser-chat'")
    if [ "$polaud" = "1" ]; then echo "  ok   G1.6: the policy's switch is audited once, as policy-sourced"
    else echo "  FAIL G1.6: policy-sourced engaged rows '$polaud', expected 1" >&2; fail=1; fi
    rm -f "$KSPOLICY"
    pipe_post "hello there, please write to $EMAIL" ""
    judge "G1.6: with the policy file removed, the request is answered again" 200 '"ok":true'
  fi
  # GA5.33: a spending quota set with the real CLI refuses the next request to the running
  # server, sends nothing, and is audited; removed, the request is answered. A quota that fits
  # counts what the model reported.
  HOME="$WORK/lk/home" "$CLI_BIN" quota set --period daily --tokens 5 >/dev/null 2>&1
  qbefore=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='quota_exceeded'")
  : > "$SEEN"
  pipe_post "hello there, please write to $EMAIL" ""
  judge "GA5.33: over the spending quota, the request is refused, saying so" 429 'would exceed the daily spending quota (0 of 5 tokens used)'
  if grep -q '^/api/generate' "$SEEN"; then echo "  FAIL GA5.33: a request over the quota reached the model" >&2; fail=1
  else echo "  ok   GA5.33: and nothing reached the model"; fi
  if [ "$(dl "SELECT COUNT() FROM audit_log WHERE event_type='quota_exceeded'")" -gt "$qbefore" ]; then echo "  ok   GA5.33: the refusal is audited as quota_exceeded"
  else echo "  FAIL GA5.33: the quota refusal was not audited" >&2; fail=1; fi
  HOME="$WORK/lk/home" "$CLI_BIN" quota set --period daily --tokens 1000000 >/dev/null 2>&1
  pipe_post "hello there, please write to $EMAIL" ""
  judge "GA5.33: within the quota it is answered" 200 '"ok":true'
  if [ "$(dl "SELECT used_tokens>0 FROM quota_usage WHERE rule_id='global'")" = "1" ]; then echo "  ok   GA5.33: and its usage is counted"
  else echo "  FAIL GA5.33: the answered request was not counted against the quota" >&2; fail=1; fi
  HOME="$WORK/lk/home" "$CLI_BIN" quota remove >/dev/null 2>&1
fi

# F3b.3: the privacy-filter sidecar as a detection layer of the pipeline. http_recorder.py
# stands in for packages/privacy-filter/server.py (OS-assigned loopback port): it answers
# /health, and /detect with "Jane Citizen" (private_person, 0.95) and "Tuesday" (0.4),
# applying the request's threshold. Regex does not find a name and the fake NER model answers
# [], so if the model does not receive the name it is because this layer found it. The layer
# is switched on the way an operator would, in config.toml, which the /api/pipeline handler
# reads per request; nothing before this point ran with it.
PF_LOG="$WORK/pf.log"
# The Ollama stand-in back to its starting model list (F5.12 above left it listing only
# gemma3:4b), so the router's default choice is installed and the request is dispatched.
pkill -f "scripts/lib/fake_ollama.py $SEEN" 2>/dev/null; sleep 0.5
FAKE_OLLAMA_DIGESTS="qwen2.5:7b=$QWEN_DIGEST,llama3:latest=$LLAMA_DIGEST" \
  python3 "$ROOT/scripts/lib/fake_ollama.py" "$SEEN" >/dev/null 2>&1 & PIDS="$PIDS $!"
for _ in $(seq 1 20); do nc -z -G 1 127.0.0.1 11434 2>/dev/null && break; sleep 0.25; done
python3 "$ROOT/scripts/lib/http_recorder.py" "$PF_LOG" "$WORK/pf.port" >/dev/null 2>&1 & PF_PID=$!; PIDS="$PIDS $PF_PID"
for _ in $(seq 1 40); do [ -s "$WORK/pf.port" ] && break; sleep 0.25; done
PF_PORT=$(cat "$WORK/pf.port" 2>/dev/null)
mkdir -p "$WORK/lk/home/.loke"
if [ -z "$PF_PORT" ]; then echo "  FAIL the privacy-filter stand-in did not start" >&2; fail=1
elif [ -e "$WORK/lk/home/.loke/config.toml" ]; then echo "  FAIL a config.toml already exists in the throwaway HOME; this check would not own it" >&2; fail=1
else
  printf '[privacy]\nprivacy_filter = true\nprivacy_filter_url = "http://127.0.0.1:%s"\nprivacy_filter_threshold = "0.5"\n' "$PF_PORT" > "$WORK/lk/home/.loke/config.toml"
  # The name comes first in each prompt below because the stand-in always reports it at offsets
  # 0 to 12, and the text at a sidecar's offsets is masked too (F3b.20).
  PFNAME="Jane Citizen"
  : > "$SEEN"; : > "$SEEN.ner"
  pipe_post "$PFNAME asked about the invoice, summarise what was said" ""
  judge "with the privacy filter configured, the request is answered" 200 '"ok":true'
  if grep -q '^GET /health' "$PF_LOG" && grep -q "^POST /detect .*$PFNAME.*\"threshold\":0.5" "$PF_LOG"; then
    echo "  ok   the pipeline asked the privacy filter, at the configured operating point"
  else echo "  FAIL the privacy filter was not asked: $(head -c 300 "$PF_LOG" 2>/dev/null)" >&2; fail=1; fi
  if [ ! -s "$SEEN" ]; then echo "  FAIL the model received no request with the privacy filter on" >&2; fail=1
  elif grep -q "$PFNAME" "$SEEN"; then echo "  FAIL the MODEL received the name the privacy filter found, in clear" >&2; fail=1
  else echo "  ok   the model did not receive the name; it saw: $(grep -o '\[PERSON_[0-9a-f]*_[0-9]*\]' "$SEEN" | head -1)"; fi
  if grep -q '\[PERSON_[0-9a-f]*_[0-9]*\]' "$SEEN"; then echo "  ok   in its place a PERSON placeholder, the pipeline's own type for the sidecar's private_person"
  else echo "  FAIL no PERSON placeholder reached the model" >&2; fail=1; fi
  case "$BODY" in
    *"$PFNAME"*) echo "  ok   and the user got the name back, restored" ;;
    *) echo "  FAIL the response did not restore the name: $(printf '%s' "$BODY" | head -c 300)" >&2; fail=1 ;;
  esac
  pflayers=$(dl "SELECT detection_layers FROM disclosure_log ORDER BY rowid DESC LIMIT 1")
  case "$pflayers" in
    scanned=*privacy_filter*\;skipped=*) echo "  ok   the disclosure record names privacy_filter among the layers that scanned: $pflayers" ;;
    *) echo "  FAIL the disclosure record's detection layers are '$pflayers'" >&2; fail=1 ;;
  esac
  # F3b.6: /api/health reports each layer of the same registry the request just ran through.
  # F3b.8 (3) added fields after each layer's reason and after uncovered_types, so each
  # needle ends at the field's own comma.
  health_get
  judge "/api/health lists the privacy filter from config.toml, enabled and answering" 200 '{"id":"openai-privacy-filter","enabled":true,"state":"healthy"'
  judge "and the in-process regex layer as healthy" 200 '{"id":"regex","enabled":true,"state":"healthy"'
  judge "with every configured layer for each type answering, no entity type is uncovered" 200 '"uncovered_types":[],'
  # The sidecar down: the layer is degraded, recorded as skipped, and nothing claims it scanned.
  kill "$PF_PID" 2>/dev/null; wait "$PF_PID" 2>/dev/null
  health_get
  judge "with the sidecar down, /api/health reports it unavailable, with the reason the pipeline records" 200 '{"id":"openai-privacy-filter","enabled":true,"state":"unavailable","reason":"privacy-filter sidecar unreachable",'
  judge "and the privacy layers as a whole degraded" 200 '"privacy_layers":{"state":"degraded"'
  # Of the sidecar's types, only SECRET (a password or key) has no other layer here to mask it:
  # NER answers PERSON, DATE, FINANCIAL and LOCATION (the sidecar's ADDRESS), regex email,
  # phone and url. Whether Presidio answers on this machine changes nothing in that list.
  judge "F3b.6: and names SECRET as the entity type no answering layer masks" 200 '"uncovered_types":["SECRET"],'
  PFALERT='governance alert: privacy layer coverage: no available detection layer masks SECRET; the layers configured for them are down: openai-privacy-filter (privacy-filter sidecar unreachable)'
  ALERTS_BEFORE=$(grep -cF "$PFALERT" "$WORK/lk/home/.loke/loke.log" 2>/dev/null)
  pipe_post "$PFNAME asked about the invoice, summarise what was said" ""
  judge "with the privacy filter down and other layers completing, the request is still answered (degraded)" 200 '"layers_degraded":'
  judge "F3b.6: and the reply names the uncovered entity type" 200 '"uncovered_entity_types":["SECRET"]'
  ALERTS_AFTER=$(grep -cF "$PFALERT" "$WORK/lk/home/.loke/loke.log" 2>/dev/null)
  if [ "${ALERTS_AFTER:-0}" -ge 1 ] && [ "${ALERTS_AFTER:-0}" -gt "${ALERTS_BEFORE:-0}" ] && ! grep -q "$PFNAME" "$WORK/lk/home/.loke/loke.log"; then
    echo "  ok   F3b.6: the request raised a governance alert naming SECRET and the down sidecar, and loke.log holds no name"
  else echo "  FAIL F3b.6: no coverage alert in loke.log for the request (before ${ALERTS_BEFORE:-0}, after ${ALERTS_AFTER:-0}), or the log holds the name" >&2; fail=1; fi
  pflayers=$(dl "SELECT detection_layers FROM disclosure_log ORDER BY rowid DESC LIMIT 1")
  case "$pflayers" in
    *skipped=*privacy_filter*) echo "  ok   and the record lists privacy_filter as skipped: $pflayers" ;;
    *) echo "  FAIL with the sidecar down the detection layers are '$pflayers'" >&2; fail=1 ;;
  esac
  # F3b.8: an organisation policy (~/.loke/loke.policy.json, read per request) that requires the
  # privacy filter refuses while the sidecar is down, the refusal F3b.6 left to it: 503 naming
  # the layer and the policy, nothing to the model, audited and alerted. A malformed policy
  # refuses even clean text; a consensus floor raises a weaker strategy, and the reply says so.
  POLICY="$WORK/lk/home/.loke/loke.policy.json"
  if [ -e "$POLICY" ]; then echo "  FAIL a loke.policy.json already exists in the throwaway HOME; the policy check would not own it" >&2; fail=1
  else
    printf '{"required_layers":["openai-privacy-filter"]}\n' > "$POLICY"
    OPALERT='governance alert: privacy organisation policy: organisation policy loke.policy.json requires the openai-privacy-filter privacy layer'
    OPALERTS_BEFORE=$(grep -cF "$OPALERT" "$WORK/lk/home/.loke/loke.log" 2>/dev/null)
    : > "$SEEN"
    pipe_post "$PFNAME asked about the invoice, summarise what was said" ""
    judge "F3b.8: a policy requiring the privacy filter refuses while the sidecar is down, naming the layer and the policy" 503 '"error":"organisation policy loke.policy.json requires the openai-privacy-filter privacy layer, and it did not scan this request: privacy-filter sidecar unreachable","refused":true'
    if [ -s "$SEEN" ]; then echo "  FAIL F3b.8: the model received a request the policy refused" >&2; fail=1
    else echo "  ok   and the model received nothing"; fi
    case "$BODY" in
      *"$PFNAME"*) echo "  FAIL F3b.8: the refusal repeats the name" >&2; fail=1 ;;
      *) echo "  ok   and the refusal does not repeat the name" ;;
    esac
    oprid=$(printf '%s' "$BODY" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("request_id",""))' 2>/dev/null)
    oprows=$(dl "SELECT group_concat(event_type,',') FROM (SELECT event_type FROM audit_log WHERE correlation_id='$oprid' ORDER BY event_type)")
    if [ -n "$oprid" ] && [ "$oprows" = "org_policy_violation,privacy_refused" ]; then echo "  ok   F3b.8: the refusal is audited as org_policy_violation and privacy_refused on its request id"
    else echo "  FAIL F3b.8: audit rows for the policy refusal are '$oprows' for '$oprid'" >&2; fail=1; fi
    OPALERTS_AFTER=$(grep -cF "$OPALERT" "$WORK/lk/home/.loke/loke.log" 2>/dev/null)
    if [ "${OPALERTS_AFTER:-0}" -gt "${OPALERTS_BEFORE:-0}" ] && ! grep -q "$PFNAME" "$WORK/lk/home/.loke/loke.log"; then
      echo "  ok   F3b.8: a governance alert names the required layer, and loke.log holds no name"
    else echo "  FAIL F3b.8: no policy alert in loke.log (before ${OPALERTS_BEFORE:-0}, after ${OPALERTS_AFTER:-0}), or the log holds the name" >&2; fail=1; fi
    # F3b.8 (6): the same refusal again is refused and audited again, but not alerted again
    # within the hour; the ledger counts it, and GET /api/layermetrics (the governance page's
    # source) shows the violations and the one alert with its occurrences.
    V_BEFORE=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='org_policy_violation'")
    pipe_post "$PFNAME asked about the invoice, summarise what was said" ""
    judge "F3b.8: the same request again is refused again" 503 '"refused":true'
    OPALERTS_AGAIN=$(grep -cF "$OPALERT" "$WORK/lk/home/.loke/loke.log" 2>/dev/null)
    V_AFTER=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='org_policy_violation'")
    OCC=$(dl "SELECT occurrences FROM governance_alert_ledger WHERE kind='privacy_org_policy' AND severity='critical' AND message LIKE 'privacy organisation policy: organisation policy loke.policy.json requires the openai-privacy-filter%'")
    if [ "$OPALERTS_AGAIN" = "$OPALERTS_AFTER" ] && [ "$V_AFTER" = "$((V_BEFORE + 1))" ] && [ "${OCC:-0}" -ge 2 ]; then
      echo "  ok   F3b.8: it is audited again (org_policy_violation $V_BEFORE -> $V_AFTER) but not alerted again; the ledger counts $OCC occurrences"
    else echo "  FAIL F3b.8: the repeat refusal: alerts ${OPALERTS_AFTER:-0} -> ${OPALERTS_AGAIN:-0}, violation rows $V_BEFORE -> $V_AFTER, occurrences '${OCC:-}'" >&2; fail=1; fi
    LMOP=$(curl -s -m 20 http://127.0.0.1:11430/api/layermetrics?window=24h | python3 -c 'import json,sys
d=json.load(sys.stdin)["org_policy"]
a=[x for x in d["alerts"] if x["severity"]=="critical" and "requires the openai-privacy-filter" in x["message"]]
print("%d/%d" % (d["violations"], a[0]["occurrences"] if a else -1))' 2>/dev/null)
    if [ "$LMOP" = "$V_AFTER/$OCC" ]; then echo "  ok   F3b.8: /api/layermetrics reports the $V_AFTER violation(s) from the audit trail and the alert's $OCC occurrences from the ledger"
    else echo "  FAIL F3b.8: /api/layermetrics org_policy says '$LMOP', the database $V_AFTER/$OCC" >&2; fail=1; fi
    printf '{"minimum_layers":"two"}\n' > "$POLICY"
    pipe_post "what is the capital of France" ""
    judge "F3b.8: a malformed policy refuses even a request with no PII, naming the fault" 503 '"error":"organisation policy loke.policy.json cannot be applied: minimum_layers must be a whole number from 0 to 4","refused":true'
    if [ -s "$SEEN" ]; then echo "  FAIL F3b.8: the model received a request the malformed policy refused" >&2; fail=1
    else echo "  ok   and the model received nothing"; fi
    # The floor: under unanimous the email (found by regex alone) would go in clear.
    printf '{"locked_consensus":"most-restrictive"}\n' > "$POLICY"
    printf '[privacy]\nconsensus_strategy = "unanimous"\n' > "$WORK/lk/home/.loke/config.toml"
    : > "$SEEN"
    pipe_post "hello there, please write to $EMAIL" ""
    judge "F3b.8: a consensus floor raises unanimous to most-restrictive, and the reply's consensus says so" 200 '"consensus":{"strategy":"most-restrictive","configured_strategy":"unanimous","raised_by":"organisation policy",'
    judge "and lists the override" 200 '"org_policy_overrides":["privacy.consensus_strategy unanimous is raised to most-restrictive"]'
    if [ ! -s "$SEEN" ]; then echo "  FAIL F3b.8: the model received nothing under the consensus floor" >&2; fail=1
    elif grep -qF "$EMAIL" "$SEEN"; then echo "  FAIL F3b.8: the model received the email in clear under the consensus floor" >&2; fail=1
    else echo "  ok   and the model did not receive the email"; fi
    oprid=$(printf '%s' "$BODY" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("request_id",""))' 2>/dev/null)
    if [ -n "$oprid" ] && [ "$(dl "SELECT COUNT() FROM audit_log WHERE correlation_id='$oprid' AND event_type='org_policy_override'")" = "1" ]; then
      echo "  ok   F3b.8: the override is audited as org_policy_override on its request id"
    else echo "  FAIL F3b.8: no org_policy_override audit row for '$oprid'" >&2; fail=1; fi
    rm -f "$POLICY"
  fi
  rm -f "$WORK/lk/home/.loke/config.toml"
fi
# MK6.16: Presidio's offsets count code points and loke's strings are bytes. http_recorder.py
# in `mcpecho` mode stands in for Presidio (configured by privacy.presidio_url, which the
# server now reads), reporting a PERSON for "Zoë Brönte" at Python's offsets. Regex finds no
# name and the fake NER model answers [], so the name is masked only if the span is placed
# exactly. Before MK6.16 the cut moved one byte left per extra byte before it, and part of the
# name reached the model ("café[PERSON_..._1]n called" was measured).
PR_LOG="$WORK/presidio.log"
python3 "$ROOT/scripts/lib/http_recorder.py" "$PR_LOG" "$WORK/presidio.port" mcpecho >/dev/null 2>&1 & PR_PID=$!; PIDS="$PIDS $PR_PID"
for _ in $(seq 1 40); do [ -s "$WORK/presidio.port" ] && break; sleep 0.25; done
PR_PORT=$(cat "$WORK/presidio.port" 2>/dev/null)
mkdir -p "$WORK/lk/home/.loke"
if [ -z "$PR_PORT" ]; then echo "  FAIL the Presidio stand-in did not start" >&2; fail=1
elif [ -e "$WORK/lk/home/.loke/config.toml" ]; then echo "  FAIL a config.toml already exists in the throwaway HOME; the Presidio check would not own it" >&2; fail=1
else
  printf '[privacy]\npresidio_url = "http://127.0.0.1:%s"\n' "$PR_PORT" > "$WORK/lk/home/.loke/config.toml"
  PRNAME="Zoë Brönte"
  : > "$SEEN"; : > "$SEEN.bodies"
  pipe_post "summarise what café — 🙂 $PRNAME asked about 東京" ""
  judge "with Presidio configured, a prompt with 2-, 3- and 4-byte characters is answered" 200 '"ok":true'
  if grep -q "^POST /analyze .*Br" "$PR_LOG"; then echo "  ok   the pipeline asked Presidio (the stand-in at privacy.presidio_url)"
  else echo "  FAIL Presidio was not asked: $(head -c 300 "$PR_LOG" 2>/dev/null)" >&2; fail=1; fi
  prsent=$(python3 -c 'import json,re,sys
try: rows=[json.loads(l) for l in open(sys.argv[1],encoding="utf-8")]
except OSError: rows=[]
gen=[r[2] for r in rows if r[1]=="/api/generate"]
if not gen: print("no /api/generate request reached the model"); sys.exit()
try: p=json.loads(gen[-1])["prompt"]
except ValueError as e: print("not strict JSON: %s"%e); sys.exit()
bad=[f for f in ("Zo","Br","nte","ë","ö") if f in p]
if bad: print("a fragment of the name reached the model (%s): %r"%(",".join(bad),p))
elif re.search(r"summarise what café — \U0001F642 \[PERSON_[0-9a-f]{4}_1\] asked about 東京",p): print("ok")
else: print("prompt differs: %r"%p)' "$SEEN.bodies" 2>&1)
  if [ "$prsent" = "ok" ]; then echo "  ok   the model received the whole name as one placeholder, every other character intact (MK6.16)"
  else echo "  FAIL with a non-ASCII prompt: $prsent" >&2; fail=1; fi
  prback=$(printf '%s' "$BODY" | python3 -c 'import json,sys
try: r=json.loads(sys.stdin.read())
except ValueError as e: print("not strict JSON: %s"%e); sys.exit()
print("ok" if sys.argv[1] in (r.get("response") or "") else "response differs: %r"%(r.get("response"),))' "$PRNAME" 2>&1)
  if [ "$prback" = "ok" ]; then echo "  ok   and the user got the name back, restored exactly"
  else echo "  FAIL the name was not restored: $prback" >&2; fail=1; fi
  rm -f "$WORK/lk/home/.loke/config.toml"
  kill "$PR_PID" 2>/dev/null; wait "$PR_PID" 2>/dev/null
fi
# F3b.2: [[privacy.layers]] in config.toml, which the /api/pipeline handler reads per request.
# The regex layer in veto mode finds the email, so the request is refused and nothing reaches
# the model; then a malformed entry refuses a request with no PII in it at all.
mkdir -p "$WORK/lk/home/.loke"
if [ -e "$WORK/lk/home/.loke/config.toml" ]; then echo "  FAIL a config.toml already exists in the throwaway HOME; the layers check would not own it" >&2; fail=1
else
  printf '[[privacy.layers]]\nid = "regex"\nmode = "veto"\n' > "$WORK/lk/home/.loke/config.toml"
  VETOMAIL="veto.check@example.com"
  : > "$SEEN"
  pipe_post "please write to $VETOMAIL about the invoice" ""
  judge "with the regex layer in veto mode, a request carrying an email is refused" 503 '"error":"the regex privacy layer is in veto mode and found PII above its threshold","refused":true'
  # F3b.10: the refusal says what each layer did, names the vetoing layer, and its per-layer
  # metrics are in the audit trail, bound to a privacy_refused row.
  judge "F3b.10: the refusal carries the per-layer summary, with the regex layer in veto mode" 503 '"privacy_layers":[{"layer":"regex","state":"completed","mode":"veto",'
  judge "and names the vetoing layer" 503 '"vetoed_by":"regex"'
  layers_clean "$VETOMAIL"
  vrid=$(printf '%s' "$BODY" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("request_id",""))' 2>/dev/null)
  vrow=$(dl "SELECT vetoed_by||' '||(SELECT length(layer_digest) FROM audit_log WHERE correlation_id='$vrid' AND event_type='privacy_refused') FROM privacy_layer_metrics WHERE correlation_id='$vrid' AND kind='consensus'")
  if [ -n "$vrid" ] && [ "$vrow" = "regex 64" ]; then echo "  ok   its metrics record the veto, bound into a privacy_refused audit row"
  else echo "  FAIL the veto's metrics or audit row are '$vrow' for '$vrid'" >&2; fail=1; fi
  case "$BODY" in
    *"$VETOMAIL"*) echo "  FAIL the refusal echoed the email it vetoed" >&2; fail=1 ;;
    *) echo "  ok   and the refusal does not repeat the email" ;;
  esac
  if [ -s "$SEEN" ]; then echo "  FAIL the model received a request the veto refused: $(head -c 200 "$SEEN")" >&2; fail=1
  else echo "  ok   and the model received nothing"; fi
  printf '[[privacy.layers]]\nid = "ner"\nmode = "block"\n' > "$WORK/lk/home/.loke/config.toml"
  pipe_post "what is the capital of France" ""
  judge "a malformed [[privacy.layers]] refuses even a request with no PII, saying why" 503 '"error":"privacy.layers in config.toml cannot be applied: config.toml line 1: mode must be detect-and-mask, detect-only or veto","refused":true'
  if [ -s "$SEEN" ]; then echo "  FAIL the model received a request the malformed config refused" >&2; fail=1
  else echo "  ok   and the model received nothing"; fi
  # F3b.5: [[privacy.entity_routing]]. CREDIT_CARD routed to Presidio must not drop the card the
  # regex layer finds: the request is still held for approval and the model receives nothing.
  printf '[[privacy.entity_routing]]\nentity_type = "CREDIT_CARD"\npreferred_layers = ["presidio"]\n' > "$WORK/lk/home/.loke/config.toml"
  : > "$SEEN"
  pipe_post "$CARDTEXT" ""
  judge "with CREDIT_CARD routed to Presidio, the regex layer's card still holds the request" 409 '"approval_required":true'
  case "$BODY" in
    *'"entity_types":"'*credit_card*) echo "  ok   and the held response names credit_card" ;;
    *) echo "  FAIL the held response does not name credit_card: $(printf '%s' "$BODY" | head -c 300)" >&2; fail=1 ;;
  esac
  if [ -s "$SEEN" ]; then echo "  FAIL the model received the card request routing was configured for" >&2; fail=1
  else echo "  ok   and the model received nothing"; fi
  printf '[[privacy.entity_routing]]\nentity_type = "private_person"\npreferred_layers = ["ner"]\n' > "$WORK/lk/home/.loke/config.toml"
  pipe_post "what is the capital of France" ""
  judge "a malformed [[privacy.entity_routing]] refuses even a request with no PII, naming the line" 503 '"error":"privacy.entity_routing in config.toml cannot be applied: config.toml line 1: entity_type private_person is not a type any layer reports","refused":true'
  if [ -s "$SEEN" ]; then echo "  FAIL the model received a request the malformed routing refused" >&2; fail=1
  else echo "  ok   and the model received nothing"; fi
  # F3b.16/F3b.17: a [privacy] threshold that is set and cannot be used refuses, under its own
  # table's name, not privacy.layers.
  printf '[privacy]\nconsensus_threshold = 1.5\n' > "$WORK/lk/home/.loke/config.toml"
  pipe_post "what is the capital of France" ""
  judge "an unusable privacy.consensus_threshold refuses even a request with no PII, naming [privacy]" 503 '"error":"[privacy] in config.toml cannot be applied: privacy.consensus_threshold = 1.5 is not a number from 0 to 1","refused":true'
  if [ -s "$SEEN" ]; then echo "  FAIL the model received a request the unusable threshold refused" >&2; fail=1
  else echo "  ok   and the model received nothing"; fi
  rm -f "$WORK/lk/home/.loke/config.toml"
fi
# GA1.5: the token optimiser, between the privacy filter and dispatch. scripts/lib/http_recorder.py
# stands in for the LLMLingua sidecar: in `echo` mode it keeps every placeholder and every other
# word; in `answer` mode it answers "short", dropping the placeholder. It is configured the way a
# user would, by the settings rows the handler reads. Judged: what the sidecar was sent (never
# the address), what the model received (compressed, or not), the restored answer, the answer's
# own report, and that the disclosure record's bytes are the octets the model received.
ll_start() {  # $1 mode; sets LLPORT and LLLOG
  LLLOG="$WORK/lingua_$1.log"; rm -f "$WORK/lingua_$1.port"
  python3 "$ROOT/scripts/lib/http_recorder.py" "$LLLOG" "$WORK/lingua_$1.port" "$1" >/dev/null 2>&1 & PIDS="$PIDS $!"
  for _ in $(seq 1 40); do [ -s "$WORK/lingua_$1.port" ] && break; sleep 0.25; done
  LLPORT=$(cat "$WORK/lingua_$1.port" 2>/dev/null)
  sqlite3 "$DB" "INSERT OR REPLACE INTO settings (key,value,value_type,namespace,updated_at) VALUES ('optimiser.llmlingua_url','http://127.0.0.1:$LLPORT','str','optimiser',datetime('now'))"
}
model_body() {  # the body of the last /api/generate the model received
  python3 -c 'import sys
b=""
for line in open(sys.argv[1],encoding="utf-8"):
    if line.startswith("/api/generate "): b=line[len("/api/generate "):].rstrip("\n")
print(b)' "$SEEN"
}
sqlite3 "$DB" "INSERT OR REPLACE INTO settings (key,value,value_type,namespace,updated_at) VALUES ('optimiser.llmlingua_min_chars','40','int','optimiser',datetime('now'))"
LONGTEXT="please write to $EMAIL about the overdue invoice from last month and ask them to confirm the payment date"
ll_start echo
: > "$SEEN"
pipe_post "$LONGTEXT" ""
judge "GA1.5: with an LLMLingua sidecar configured, a long prompt is answered" 200 '"ok":true'
judge "and the answer reports the compression it measured" 200 '"optimisation":{"method":"llmlingua","applied":true,"reason":"","bytes_before":'
judge "and restores the address the model was given as a placeholder" 200 "$EMAIL"
judge "F3b.10: and the answer carries the per-layer summary" 200 '"privacy_layers":[{"layer":"regex","state":"completed","mode":"detect-and-mask",'
layers_clean "$EMAIL"
mb=$(model_body)
if grep -q 'POST /compress .*invoice' "$LLLOG" && ! grep -q "$EMAIL" "$LLLOG"; then
  echo "  ok   the sidecar was sent the anonymised prompt, never the address"
else echo "  FAIL the sidecar was not sent the anonymised prompt, or was sent the address" >&2; fail=1; fi
if [ -n "$mb" ] && [[ "$mb" != *invoice* ]] && [[ "$mb" != *payment* ]] && [[ "$mb" == *'[EMAIL_'* ]] && [[ "$mb" != *"$EMAIL"* ]]; then
  echo "  ok   the model received the compressed prompt, placeholder intact"
else echo "  FAIL the model did not receive the compressed prompt: $(printf '%s' "$mb" | head -c 200)" >&2; fail=1; fi
mbytes=$(printf '%s' "$mb" | python3 -c 'import sys; print(len(sys.stdin.buffer.read()))')
lastbytes=$(dl "SELECT bytes_body FROM disclosure_log ORDER BY occurred_at DESC, rowid DESC LIMIT 1")
if [ "$lastbytes" = "$mbytes" ] && [[ "$BODY" == *"\"disclosure\":{\"bytes_body\":$mbytes,"* ]]; then
  echo "  ok   its disclosure record and its answer both say $mbytes bytes, the octets the model received"
else echo "  FAIL disclosure bytes '$lastbytes' do not match the $mbytes octets the model received" >&2; fail=1; fi
stages=$(dl "SELECT savings_by_stage FROM metrics_raw ORDER BY rowid DESC LIMIT 1")
case "$stages" in
  optimiser=llmlingua\;bytes=*) echo "  ok   and its metrics row records the compression: $stages" ;;
  *) echo "  FAIL the metrics row does not record the compression: '$stages'" >&2; fail=1 ;;
esac
ll_start answer
: > "$SEEN"
pipe_post "$LONGTEXT" ""
judge "a sidecar that drops the placeholder is refused, and the request still answered" 200 '"optimisation":{"method":"none","applied":false,"reason":"placeholder_lost'
judge "with the address restored" 200 "$EMAIL"
mb=$(model_body)
if [[ "$mb" == *invoice* ]] && [[ "$mb" == *'[EMAIL_'* ]] && [[ "$mb" != *'"prompt":"short"'* ]]; then
  echo "  ok   and the model received the whole anonymised prompt, not the compression"
else echo "  FAIL the model did not receive the uncompressed prompt: $(printf '%s' "$mb" | head -c 200)" >&2; fail=1; fi
sqlite3 "$DB" "DELETE FROM settings WHERE key IN ('optimiser.llmlingua_url','optimiser.llmlingua_min_chars')"

# DA1.10, spec 6.3 (A15) and G2: after every dispatch above, `loke audit verify` finds the
# hash chain intact, with each disclosure record bound into it, and no orphan either way.
# Then, on a copy of the store: a reserve field edited in one disclosure row breaks the chain,
# and a deleted disclosure row is reported as an llm_dispatch row with no disclosure row.
if [ -x "$CLI_BIN" ]; then
  bound=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='llm_dispatch' AND length(disclosure_digest)=64")
  disp=$(dl "SELECT COUNT() FROM audit_log WHERE event_type='llm_dispatch'")
  if [ -n "$disp" ] && [ "$disp" -gt 0 ] && [ "$bound" = "$disp" ]; then echo "  ok   all $disp llm_dispatch audit rows carry the digest of their disclosure record"
  else echo "  FAIL $bound of $disp llm_dispatch audit rows carry a disclosure digest" >&2; fail=1; fi
  AV=$(HOME="$WORK/lk/home" "$CLI_BIN" audit verify 2>&1); avrc=$?
  case "$avrc:$AV" in
    "0:"*"audit chain intact"*"0 disclosure row(s) with no audit row, 0 llm_dispatch row(s) with no disclosure row (reconciled)"*)
      echo "  ok   loke audit verify: chain intact and reconciled over $(dl "SELECT COUNT() FROM disclosure_log") disclosure rows" ;;
    *) echo "  FAIL loke audit verify exited $avrc: $(printf '%s' "$AV" | head -c 600)" >&2; fail=1 ;;
  esac
  mkdir -p "$WORK/tamper/home/.loke"
  TDB="$WORK/tamper/home/.loke/loke.db"
  sqlite3 "$DB" ".backup '$TDB'"
  tcid=$(sqlite3 "$TDB" "SELECT correlation_id FROM disclosure_log WHERE state='completed' ORDER BY rowid LIMIT 1")
  sqlite3 "$TDB" "UPDATE disclosure_log SET bytes_body=bytes_body+1 WHERE correlation_id='$tcid'"
  AV=$(HOME="$WORK/tamper/home" "$CLI_BIN" audit verify 2>&1); avrc=$?
  tid=$(sqlite3 "$TDB" "SELECT id FROM audit_log WHERE correlation_id='$tcid' AND event_type='llm_dispatch'")
  case "$avrc:$AV" in
    "1:"*"AUDIT CHAIN BROKEN"*"at id $tid: the disclosure_log row"*) echo "  ok   a disclosure row's bytes_body edited by one: the chain breaks at its llm_dispatch row" ;;
    *) echo "  FAIL an edited disclosure row was not detected at '$tid' (exit $avrc): $(printf '%s' "$AV" | head -c 600)" >&2; fail=1 ;;
  esac
  sqlite3 "$TDB" "DELETE FROM disclosure_log WHERE correlation_id='$tcid'"
  AV=$(HOME="$WORK/tamper/home" "$CLI_BIN" audit verify 2>&1); avrc=$?
  case "$avrc:$AV" in
    "1:"*"0 disclosure row(s) with no audit row, 1 llm_dispatch row(s) with no disclosure row"*"llm_dispatch row with no disclosure row: $tcid"*)
      echo "  ok   and the row deleted, the reconciliation reports it by correlation id" ;;
    *) echo "  FAIL a deleted disclosure row was not reported (exit $avrc): $(printf '%s' "$AV" | head -c 600)" >&2; fail=1 ;;
  esac
  # F3b.10: every audit row on a request with per-layer metrics binds them (layer_digest), and
  # on another copy, a metrics row edited by one breaks the chain at that request's first row.
  unbound=$(dl "SELECT COUNT() FROM audit_log a WHERE EXISTS (SELECT 1 FROM privacy_layer_metrics p WHERE p.correlation_id=a.correlation_id) AND length(COALESCE(a.layer_digest,''))<>64")
  lbound=$(dl "SELECT COUNT() FROM audit_log WHERE length(layer_digest)=64")
  if [ "$unbound" = "0" ] && [ -n "$lbound" ] && [ "$lbound" -gt 0 ]; then echo "  ok   F3b.10: $lbound audit rows bind their request's per-layer metrics, and none on such a request does not"
  else echo "  FAIL $unbound audit row(s) on a request with per-layer metrics do not bind them ($lbound bound)" >&2; fail=1; fi
  # F3b.10: the per-entity record. Every request the built binary recorded has one entity row
  # per detection its consensus resolved, each naming layer ids, a type and mask or pass (no
  # value: the dump check below finds none of the planted values or their sha256 in any row).
  ents=$(dl "SELECT COUNT() FROM privacy_layer_metrics WHERE kind='entity'")
  eshort=$(dl "SELECT COUNT() FROM privacy_layer_metrics c WHERE c.kind='consensus' AND c.resolved <> (SELECT COUNT() FROM privacy_layer_metrics e WHERE e.correlation_id=c.correlation_id AND e.kind='entity')")
  eodd=$(dl "SELECT COUNT() FROM privacy_layer_metrics WHERE kind='entity' AND (mode NOT IN ('mask','pass') OR state<>'resolved' OR layer_id GLOB '*[@=]*' OR layer_id='')")
  if [ -n "$ents" ] && [ "$ents" -gt 0 ] && [ "$eshort" = "0" ] && [ "$eodd" = "0" ]; then echo "  ok   F3b.10: $ents entity rows, one per resolved detection of every recorded request, each naming layer ids, a type and mask or pass"
  else echo "  FAIL F3b.10: entity rows '$ents', requests short of one per resolved detection '$eshort', odd rows '$eodd'" >&2; fail=1; fi
  mkdir -p "$WORK/tamper2/home/.loke"
  TDB2="$WORK/tamper2/home/.loke/loke.db"
  sqlite3 "$DB" ".backup '$TDB2'"
  lcid=$(sqlite3 "$TDB2" "SELECT a.correlation_id FROM audit_log a WHERE length(a.layer_digest)=64 ORDER BY a.created_at, a.rowid LIMIT 1")
  lid=$(sqlite3 "$TDB2" "SELECT id FROM audit_log WHERE correlation_id='$lcid' ORDER BY created_at, rowid LIMIT 1")
  sqlite3 "$TDB2" "UPDATE privacy_layer_metrics SET detections=detections+1 WHERE correlation_id='$lcid' AND kind='layer' AND layer_id='regex'"
  AV=$(HOME="$WORK/tamper2/home" "$CLI_BIN" audit verify 2>&1); avrc=$?
  case "$avrc:$AV" in
    "1:"*"AUDIT CHAIN BROKEN"*"at id $lid: the privacy_layer_metrics rows"*) echo "  ok   a per-layer metrics row edited by one: the chain breaks at its request's audit row" ;;
    *) echo "  FAIL an edited per-layer metrics row was not detected at '$lid' (exit $avrc): $(printf '%s' "$AV" | head -c 600)" >&2; fail=1 ;;
  esac
fi
# F3b.10: the planted values are in no row of the database, nor their sha256: the email
# every dispatch above was asked about, and the one the veto refused.
dump=$(sqlite3 "$DB" .dump 2>/dev/null)
for planted in "$EMAIL" "$VETOMAIL"; do
  ph=$(printf '%s' "$planted" | shasum -a 256 | cut -d' ' -f1)
  if [ -z "$dump" ]; then echo "  FAIL the database could not be dumped to search it" >&2; fail=1
  elif [[ "$dump" == *"$planted"* ]] || [[ "$dump" == *"$ph"* ]]; then echo "  FAIL the database holds '$planted' or its sha256" >&2; fail=1
  else echo "  ok   F3b.10: the database holds neither '$planted' nor its sha256"; fi
done
# RG1.9: moke's /api/presets, which the governance page is built from, carries both APRA
# presets under their registry names, every rule with a status that is never "enforced", and
# says presets are not enforced on the request path.
PRES=$(curl -s -m 10 http://127.0.0.1:11432/api/presets)
pv=$(printf '%s' "$PRES" | python3 -c '
import json,sys
try: d=json.load(sys.stdin)
except Exception as e: print("not JSON: %s" % e); sys.exit()
p={x["id"]:x for x in d.get("presets",[])}
bad=[]
for i,n in (("apra-cps-234","APRA CPS 234 "),("apra-cps-230","APRA CPS 230 ")):
    if i not in p or not p[i]["name"].startswith(n): bad.append("%s missing or misnamed" % i)
st={r["status"] for x in d.get("presets",[]) for r in x["rules"]}
if not st <= {"evaluable","documentation","unimplemented","unclassified"}: bad.append("statuses %s" % sorted(st))
deg=[r["status"] for r in p.get("apra-cps-230",{}).get("rules",[]) if r["id"]=="cps230-degrade-to-local"]
if deg!=["unimplemented"]: bad.append("cps230-degrade-to-local is %s" % deg)
if d.get("enforced_on_request_path") is not False or "not enforced on the request path" not in d.get("enforcement_note",""): bad.append("enforcement not stated")
print("; ".join(bad) or "ok %d" % len(p))
')
case "$pv" in
  ok*) echo "  ok   RG1.9: /api/presets lists the registry's presets (${pv#ok }), both APRA presets by name, nothing shown enforced" ;;
  *) echo "  FAIL RG1.9 /api/presets: $pv" >&2; fail=1 ;;
esac
# MK6.13: no body loke sent to the model in this whole run was one Ollama's decoder refuses.
if [ -s "$SEEN.badjson" ]; then echo "  FAIL the model was sent a body that is not strict JSON: $(head -c 300 "$SEEN.badjson")" >&2; fail=1
else echo "  ok   every body sent to the model in this run was strict JSON"; fi

[ "$fail" -eq 0 ] || { echo "smoke_e2e: FAILED" >&2; exit 1; }
echo "smoke_e2e: OK — anonymised on the way out, restored on the way back"
