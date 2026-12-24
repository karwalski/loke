#!/usr/bin/env bash
# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
#
# F3.9f, F3.9g: the built `loke proxy` against clients that stall, stop short or send too much
# (scripts/lib/proxy_framing.py). Every port is one the OS hands out and HOME is a throwaway, so
# it needs no fixed-port lock. About 45 seconds, most of it waiting out stalled connections.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLIBIN="${CLIBIN:-$ROOT/build/trees/loke-cli/loke-cli}"
if [ ! -x "$CLIBIN" ]; then
  echo "smoke_proxy_framing: $CLIBIN is missing; run scripts/build_trees.sh loke-cli" >&2
  exit 1
fi
WORK=$(mktemp -d "${TMPDIR:-/tmp}/loke-proxy-framing.XXXXXX") || exit 1
trap 'rm -rf "$WORK"' EXIT
python3 "$ROOT/scripts/lib/proxy_framing.py" "$CLIBIN" "$ROOT/scripts/lib/http_recorder.py" "$WORK"
