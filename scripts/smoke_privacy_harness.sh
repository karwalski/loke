#!/usr/bin/env bash
# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
#
# smoke_privacy_harness.sh — the privacy pipeline test harness over the REAL request path. (F3.9)
#
# It starts the BUILT loke binary and puts scripts/lib/http_recorder.py where loke expects
# Ollama, in `harness` mode: the recorder logs every request it receives and answers
# /api/generate with the prompt it was given, as a model that repeats its input would, and its
# NER answer names "Jane Citizen" only when the text holds that name. Then
# scripts/lib/privacy_harness.py sends POST /api/pipeline once for every pair of
#
#   - every built-in prompt template in core.privacy.template (read from its source), and
#   - every detector type the regex layer emits, plus a PERSON for the NER layer and a
#     control with no identifier in it,
#
# filling the template's parameters with raw data that carries the identifier. Each request is
# judged on what the RECORDER logged, never on what loke says it sent:
#
#   1. no raw identifier arrived in any request except the local NER layer's own /api/chat
#      (which is sent the text in clear, by design, to a loopback host);
#   2. the model's prompt carries a placeholder of the detector's type where the value was;
#   3. what the user is answered is the model's reply with every placeholder restored, byte
#      for byte (the echo makes the expected answer exact);
#   4. a request held for approval (RESTRICTED data) sent nothing to the model at all, and
#      after approval through POST /api/approve sends as in 1-3;
#   5. the guardian system prompt reached the model, at the start of /api/generate's `system`
#      (F3.9a: an expected failure until the fix; a required pass now).
#
# and, outside the matrix, one system-prompt cell per detector case (F3.9b): the identifier in
# the caller's `system_prompt`, none in the text. The value must reach no request but the NER
# layer's, and the model's `system` must carry the guardian and then a placeholder of its type.
#
# loke dispatches to Ollama at the fixed address 127.0.0.1:11434, so this takes the fixed-port
# lock that smoke_e2e.sh and smoke_ui.sh hold, and refuses to start if that port is taken.
# loke itself serves on $SMOKE_PORT (default 11498). Throwaway HOME: no real key, no real
# audit trail. Nothing here contacts anything but loopback.
#
#   scripts/smoke_privacy_harness.sh                    # packages/browser/build/loke-smoke (X8.9)
#   LOKE_BIN=/path/to/mutant scripts/smoke_privacy_harness.sh
#   HARNESS_REPORT=cells.json HARNESS_RECORD=benchmarks/results/x.jsonl scripts/smoke_privacy_harness.sh
#
# Then six no-custody cells (F3.9c): a request carrying its dataset, whose cells include words of
# the guardian. Clean ones must reach the model with the guardian as the start of `system`, byte
# for byte; a cell (a guardian word or not) in the question or system prompt must be refused.
#
# After the matrix, a registered privacy model (F3b.7, scripts/lib/model_layer_smoke.py): a
# `tokenmodel` recorder stands in for the model's sidecar, and the request is judged on what
# reached the Ollama stand-in and on the decision trace's detection_layers.
#
# Then one fallback request (F5.3a, scripts/lib/fallback_smoke.py): the stand-in is
# restarted with the first local choice failing, and the next local hop must answer.
#
# Then the CLI path, `loke ask` (F3.9, F5.3), over the BUILT loke-cli binary
# (build/trees/loke-cli/loke-cli, or LOKE_CLI_BIN): the same template x case matrix and the
# system-prompt cells, one `loke ask` process each, with a throwaway HOME whose config.toml points
# providers.ollama_url at its own stand-in on a port the OS hands out. Judged on what that
# stand-in received, as above, and on what each run wrote to loke.db: one completed disclosure
# row per hop sent whose bytes_body is the octets received, its two audit rows bound to it; none
# for a hop the kill switch refused; `loke audit verify` passing; and no raw identifier anywhere
# in the database file. Then a fallback run with the first model failing: two rows, failed and
# completed, on <id> and <id>-h1.
#
# Then the CLI proxy, `loke proxy claude-code` (F3.9, F3b.19), over the same binary and HOME:
# one proxy process, one HTTP request per cell of the same matrix and system-prompt cells,
# judged on what its own stand-in received and on the disclosure and audit rows (use case
# cli-proxy); every tax file number cell refused for approval, as `loke ask` refuses it, with its
# policy_require_approval row; a cross-origin request (foreign Origin and Host) answered 403 with
# nothing reaching the stand-in; the kill switch; `loke audit verify`; no raw identifier in loke.db.
#
# What it does NOT cover: the Anthropic route (its endpoint is fixed to the real provider, so
# no stand-in can take its place in the binary; tests/integration/test_system_prompt_disclosure.tk
# and test_browser_fallback.tk drive the route against a recorder instead), and detection recall, which is measured against the corpus in
# tests/integration/test_detection_recall.tk. Each detector type is exercised with one value the
# regex layer is known to detect.

set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/packages/browser"
BIN="${LOKE_BIN:-$SRC/build/loke-smoke}"  # X8.9: the smoke build, on a throwaway keychain
CLIBIN="${LOKE_CLI_BIN:-$ROOT/build/trees/loke-cli/loke-cli}"
PORT="${SMOKE_PORT:-11498}"
OLLAMA_PORT=11434

[ -x "$BIN" ] || { echo "smoke_privacy_harness: $BIN not built; run scripts/build_loke.sh" >&2; exit 1; }
[ -x "$CLIBIN" ] || { echo "smoke_privacy_harness: $CLIBIN not built; run scripts/build_trees.sh loke-cli" >&2; exit 1; }

. "$ROOT/scripts/lib/fixedports_lock.sh"
acquire_fixedports || { echo "smoke_privacy_harness: could not get the fixed-port lock" >&2; exit 1; }
. "$ROOT/scripts/lib/port_owner.sh"
refuse_if_port_busy smoke_privacy_harness "$PORT" || { release_fixedports; exit 1; }
refuse_if_port_busy smoke_privacy_harness "$OLLAMA_PORT" || { release_fixedports; exit 1; }

WORK=$(mktemp -d "${TMPDIR:-/tmp}/loke_privharness.XXXXXX")
PIDS=""
cleanup() {
  for p in $PIDS; do kill "$p" 2>/dev/null; done
  pkill -f "$WORK/" 2>/dev/null
  rm -rf "$WORK"
  release_fixedports
}
trap cleanup EXIT INT TERM

for d in pages templates static; do [ -d "$SRC/$d" ] && cp -R "$SRC/$d" "$WORK/"; done
cp "$BIN" "$WORK/loke"
sed -E "s/^([[:space:]]*port[[:space:]]*=).*/\1 $PORT/" "$SRC/ooke.toml" > "$WORK/ooke.toml"
mkdir -p "$WORK/home"

# The models the router's static catalogue chooses for local text (as smoke_e2e.sh lists).
RECORDER_PORT=$OLLAMA_PORT RECORDER_MODELS="qwen2.5:7b,llama3:latest,gemma3:4b" \
  python3 "$ROOT/scripts/lib/http_recorder.py" "$WORK/model.log" "$WORK/model.port" harness \
  >/dev/null 2>&1 & PIDS="$PIDS $!"
RECPID=$!
( cd "$WORK" && HOME="$WORK/home" exec ./loke > "$WORK/serve.log" 2>&1 ) & PIDS="$PIDS $!"
LOKEPID=$!

up=0
for _ in $(seq 1 60); do
  if [ -s "$WORK/model.port" ] && curl -s -o /dev/null -m 1 "http://127.0.0.1:$PORT/api/health"; then up=1; break; fi
  sleep 0.25
done
if [ "$up" -ne 1 ]; then
  echo "smoke_privacy_harness: loke or the stand-in never came up" >&2
  tail -5 "$WORK/serve.log" >&2
  exit 1
fi
assert_port_owner smoke_privacy_harness "$PORT" "$LOKEPID" || exit 1
assert_port_owner smoke_privacy_harness "$OLLAMA_PORT" "$RECPID" || exit 1

python3 "$ROOT/scripts/lib/privacy_harness.py" \
  --loke "http://127.0.0.1:$PORT" \
  --bodies "$WORK/model.log.bodies" \
  --templates "$ROOT/packages/core/src/privacy/template.tk" \
  ${HARNESS_REPORT:+--report "$HARNESS_REPORT"} \
  ${HARNESS_RECORD:+--record "$HARNESS_RECORD"}
rc=$?
# For inspection: every request the stand-in received, kept when HARNESS_BODIES names a file.
[ -n "${HARNESS_BODIES:-}" ] && cp "$WORK/model.log.bodies" "$HARNESS_BODIES"

# F3b.7 (8), (6): a registered privacy model on /api/pipeline. A recorder in `tokenmodel` mode
# on a port the OS hands out stands in for packages/privacy-filter/server.py serving the model;
# scripts/lib/model_layer_smoke.py registers it through POST /api/privacymodels, judges what
# the Ollama stand-in and the model's sidecar received and what loke.db's decision trace and
# disclosure record name, then removes it and sends the request again as the control.
python3 "$ROOT/scripts/lib/http_recorder.py" "$WORK/tokenmodel.log" "$WORK/tokenmodel.port" tokenmodel \
  >/dev/null 2>&1 & PIDS="$PIDS $!"
TMPID=$!
for _ in $(seq 1 40); do [ -s "$WORK/tokenmodel.port" ] && break; sleep 0.25; done
if [ -s "$WORK/tokenmodel.port" ]; then
  python3 "$ROOT/scripts/lib/model_layer_smoke.py" --loke "http://127.0.0.1:$PORT" --bodies "$WORK/model.log.bodies" \
    --model-url "http://127.0.0.1:$(cat "$WORK/tokenmodel.port")" --model-bodies "$WORK/tokenmodel.log.bodies" \
    --home "$WORK/home" || rc=1
else
  echo "smoke_privacy_harness: the token-model stand-in never came up" >&2
  rc=1
fi
kill "$TMPID" 2>/dev/null; wait "$TMPID" 2>/dev/null

# F5.3a: the fallback chain over the real binary. The stand-in is restarted on the same port
# with the router's first local choice failing, and one request is judged on its reply and on
# what each hop received (scripts/lib/fallback_smoke.py).
kill "$RECPID" 2>/dev/null; wait "$RECPID" 2>/dev/null
RECORDER_PORT=$OLLAMA_PORT RECORDER_MODELS="qwen2.5:7b,llama3:latest,gemma3:4b" RECORDER_FAIL_MODELS="qwen2.5:7b" \
  python3 "$ROOT/scripts/lib/http_recorder.py" "$WORK/fallback.log" "$WORK/fallback.port" harness \
  >/dev/null 2>&1 & PIDS="$PIDS $!"
RECPID=$!
for _ in $(seq 1 40); do [ -s "$WORK/fallback.port" ] && break; sleep 0.25; done
if [ -s "$WORK/fallback.port" ] && assert_port_owner smoke_privacy_harness "$OLLAMA_PORT" "$RECPID"; then
  python3 "$ROOT/scripts/lib/fallback_smoke.py" --loke "http://127.0.0.1:$PORT" --bodies "$WORK/fallback.log.bodies" || rc=1
else
  echo "smoke_privacy_harness: the fallback stand-in never came up" >&2
  rc=1
fi
kill "$RECPID" 2>/dev/null; wait "$RECPID" 2>/dev/null

# F3.9 / F5.3: `loke ask` over the built loke-cli. Its stand-in listens on a port the OS hands
# out, named in the throwaway HOME's config.toml (providers.ollama_url); Presidio's address is a
# closed loopback port, as on the browser phase where nothing answers it. That port is taken from
# the OS (bind port 0, read it, close) rather than fixed: the fixed 59998 it used before sits in
# the ephemeral range, where any program may be listening (X8.12).
DEADPRESIDIO=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()') || exit 1
CLIHOME="$WORK/clihome"
mkdir -p "$CLIHOME/.loke"
start_cli_recorder() {  # $1 log name, $2 models that fail
  RECORDER_MODELS="qwen2.5:7b,llama3:latest,gemma3:4b" RECORDER_FAIL_MODELS="$2" \
    python3 "$ROOT/scripts/lib/http_recorder.py" "$WORK/$1.log" "$WORK/$1.port" harness \
    >/dev/null 2>&1 & PIDS="$PIDS $!"
  RECPID=$!
  for _ in $(seq 1 40); do [ -s "$WORK/$1.port" ] && break; sleep 0.25; done
  [ -s "$WORK/$1.port" ] || return 1
  printf '[providers]\nollama_url = "http://127.0.0.1:%s"\n\n[privacy]\npresidio_url = "http://127.0.0.1:%s"\n' \
    "$(cat "$WORK/$1.port")" "$DEADPRESIDIO" > "$CLIHOME/.loke/config.toml"
}
if start_cli_recorder cli ""; then
  python3 "$ROOT/scripts/lib/privacy_harness.py" --templates "$ROOT/packages/core/src/privacy/template.tk" \
    --cli-bin "$CLIBIN" --cli-home "$CLIHOME" --cli-bodies "$WORK/cli.log.bodies" \
    ${HARNESS_CLI_REPORT:+--report "$HARNESS_CLI_REPORT"} || rc=1
else
  echo "smoke_privacy_harness: the CLI stand-in never came up" >&2
  rc=1
fi
kill "$RECPID" 2>/dev/null; wait "$RECPID" 2>/dev/null
if start_cli_recorder clifallback "qwen2.5:7b"; then
  python3 "$ROOT/scripts/lib/privacy_harness.py" --templates "$ROOT/packages/core/src/privacy/template.tk" \
    --cli-bin "$CLIBIN" --cli-home "$CLIHOME" --cli-fallback-bodies "$WORK/clifallback.log.bodies" || rc=1
else
  echo "smoke_privacy_harness: the CLI fallback stand-in never came up" >&2
  rc=1
fi

kill "$RECPID" 2>/dev/null; wait "$RECPID" 2>/dev/null

# F3.9 / F3b.19: the CLI proxy, `loke proxy claude-code`, over the same binary and HOME, against
# its own stand-in. privacy_harness.py starts the proxy on a port the OS hands out, sends each
# cell as an HTTP request, and stops it (proxy_phase).
if start_cli_recorder proxy ""; then
  python3 "$ROOT/scripts/lib/privacy_harness.py" --templates "$ROOT/packages/core/src/privacy/template.tk" \
    --cli-bin "$CLIBIN" --cli-home "$CLIHOME" --proxy-bodies "$WORK/proxy.log.bodies" \
    ${HARNESS_PROXY_REPORT:+--report "$HARNESS_PROXY_REPORT"} || rc=1
else
  echo "smoke_privacy_harness: the proxy stand-in never came up" >&2
  rc=1
fi

if [ "$rc" -ne 0 ]; then
  echo "smoke_privacy_harness: FAILED (loke log tail follows)" >&2
  tail -5 "$WORK/serve.log" >&2
fi
exit "$rc"
