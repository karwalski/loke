#!/usr/bin/env bash
# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
#
# smoke_exo_status.sh — run the built `loke companion exo status --port <n>` against
# scripts/lib/http_recorder.py posing as Exo's REST API on 127.0.0.1, and judge what it
# prints, its exit status, and what reached the stand-in. (F8.4)
#
# Three cases: an Exo that answers (the recorder's one node is reported, exit 0), one that is
# up but answers an error object to everything (no node read, exit 1), and nothing listening
# (not reachable, exit 1). The command is read-only, so nothing but GETs may arrive.
#
# The stand-ins take ports from the OS and HOME is a throwaway directory, so no lock is needed
# and the real ~/.loke is never read. About a second.
#
#   scripts/smoke_exo_status.sh        # uses build/trees/loke-cli/loke-cli

set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BIN="$ROOT/build/trees/loke-cli/loke-cli"
[ -x "$BIN" ] || { echo "smoke_exo_status: $BIN not built; run scripts/build_trees.sh loke-cli" >&2; exit 1; }

WORK=$(mktemp -d "${TMPDIR:-/tmp}/loke_exo_smoke.XXXXXX")
APID=
GPID=
cleanup() {
  [ -n "$APID" ] && kill "$APID" 2>/dev/null
  [ -n "$GPID" ] && kill "$GPID" 2>/dev/null
  rm -rf "$WORK"
}
trap cleanup EXIT INT TERM

python3 "$ROOT/scripts/lib/http_recorder.py" "$WORK/ans.log" "$WORK/ans.port" answer &
APID=$!
python3 "$ROOT/scripts/lib/http_recorder.py" "$WORK/garb.log" "$WORK/garb.port" garbage &
GPID=$!
for _ in $(seq 1 50); do [ -s "$WORK/ans.port" ] && [ -s "$WORK/garb.port" ] && break; sleep 0.1; done
APORT=$(cat "$WORK/ans.port" 2>/dev/null)
GPORT=$(cat "$WORK/garb.port" 2>/dev/null)
[ -n "$APORT" ] && [ -n "$GPORT" ] || { echo "smoke_exo_status: the recorders did not start" >&2; exit 1; }
mkdir -p "$WORK/home"

FAILS=0
check() { # $1 = label, $2 = 0 if it held
  if [ "$2" -eq 0 ]; then echo "  ok    $1"; else echo "  FAIL  $1"; FAILS=$((FAILS+1)); fi
}

echo "smoke_exo_status: stand-ins on 127.0.0.1:$APORT (answer) and :$GPORT (garbage)"

HOME="$WORK/home" "$BIN" companion exo status --port "$APORT" >"$WORK/up.txt" 2>&1; rc=$?
check "an answering Exo exits 0" $([ "$rc" -eq 0 ]; echo $?)
check "and the report names its one node and device" $(grep -q "Exo cluster: 1 nodes, 16" "$WORK/up.txt" && grep -q "recorder(16" "$WORK/up.txt"; echo $?)
check "GET /v1/health and GET /v1/nodes reached it" $(grep -qs "^GET /v1/health" "$WORK/ans.log" && grep -qs "^GET /v1/nodes" "$WORK/ans.log"; echo $?)
check "and nothing else did: status is read-only" $([ "$(grep -cv '^GET /v1/' "$WORK/ans.log" || true)" = 0 ]; echo $?)

HOME="$WORK/home" "$BIN" companion exo status --port "$GPORT" >"$WORK/garb.txt" 2>&1; rc=$?
check "an Exo answering an error object exits 1" $([ "$rc" -eq 1 ]; echo $?)
check "and says it read no node" $(grep -q "no node that could be read" "$WORK/garb.txt"; echo $?)

kill "$APID" 2>/dev/null; wait "$APID" 2>/dev/null; APID=
HOME="$WORK/home" "$BIN" companion exo status --port "$APORT" >"$WORK/down.txt" 2>&1; rc=$?
check "with nothing listening it exits 1" $([ "$rc" -eq 1 ]; echo $?)
check "and says Exo is not reachable" $(grep -q "Exo: not reachable at http://localhost:$APORT" "$WORK/down.txt"; echo $?)

HOME="$WORK/home" "$BIN" companion exo status --host 10.0.0.2 >"$WORK/usage.txt" 2>&1
check "--host is refused with the usage" $(grep -q "usage: loke companion exo status" "$WORK/usage.txt"; echo $?)

if [ "$FAILS" -ne 0 ]; then
  for f in up garb down usage; do echo "--- $f ---"; cat "$WORK/$f.txt"; done
  echo "--- recorder log ---"; cat "$WORK/ans.log" 2>/dev/null
  echo "smoke_exo_status: $FAILS check(s) FAILED"
  exit 1
fi
echo "smoke_exo_status: all checks passed"
