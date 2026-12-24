#!/bin/sh
# encode.sh — build the F4 TOON driver and run it over the benchmark payloads (VM1.7).
#
#   TOKE_DIR=... BUILDDIR=... benchmarks/toon/encode.sh <outdir>
#
# Writes <outdir>/<payload>.json (minified, from run.py) and the driver's encodings beside
# them. Then: python3 benchmarks/toon/run.py --encoded <outdir>
#
# It links against the archives scripts/run_tests.sh builds ($BUILDDIR/libloke.a and
# $BUILDDIR/libtokestd.a), so build loke and run the tests once first. The encoder is loke's
# codec at the pinned toolchain and std.toon at the same pin, NOT the toon-format/toon
# reference implementation, and every figure run.py reports from it says so.
set -e
OUT="$1"
if [ -z "$OUT" ]; then echo "usage: $0 <outdir>" >&2; exit 2; fi
TOKEDIR="${TOKE_DIR:?set TOKE_DIR to the pinned toke}"
BUILDDIR="${BUILDDIR:?set BUILDDIR}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
STDLIB_A="$BUILDDIR/libtokestd.a"
LOKE_A="$BUILDDIR/libloke.a"
for a in "$STDLIB_A" "$LOKE_A"; do
  if [ ! -f "$a" ]; then
    echo "encode.sh: $a missing — run scripts/build_loke.sh and scripts/run_tests.sh first" >&2
    exit 3
  fi
done
mkdir -p "$OUT" "$BUILDDIR/toonbench"
BIN="$BUILDDIR/toonbench/toonenc"
"$TOKEDIR/toke" --config="$REPO/tkc.toml" -I "$REPO/build/interfaces" \
  --emit-llvm --out "$BIN.ll" "$REPO/benchmarks/toon/driver/toonenc.tk"
VENDOR="$TOKEDIR/stdlib/vendor"
clang -std=c99 -O1 -Wno-override-module -L/opt/homebrew/lib -x ir "$BIN.ll" -x none "$LOKE_A" "$STDLIB_A" \
  -o "$BIN" -lm -lz -lsqlite3 -lssl -lcrypto -framework Security -framework CoreFoundation
NAMES=$(python3 "$REPO/benchmarks/toon/run.py" --write-payloads "$OUT")
# shellcheck disable=SC2086
mkdir -p "$BUILDDIR/toonbench/home"
# A throwaway HOME: the driver touches only <outdir>, and this keeps it that way.
HOME="$BUILDDIR/toonbench/home" "$BIN" "$OUT" $NAMES
echo "encoded: $NAMES"
echo "toke: $(cat "$TOKEDIR/VERSION" 2>/dev/null) ($(git -C "$TOKEDIR" rev-parse --short HEAD 2>/dev/null || echo unknown))"
