#!/bin/sh
# check_smoke_keychain.sh — the production loke binary has no path to the smoke keychain (X8.9).
#
# The smoke servers run packages/browser/build/loke-smoke, a second link of the loke objects
# with core.storage.keychain swapped for build/smoke/keychain.tk, which selects a throwaway
# keychain (std.keychain.create + std.keychain.use) before each keychain call. The production
# binary, packages/browser/build/loke, must have no way to do that: the selection is a build
# choice, not a runtime input. Checked three ways, after a build:
#
#   1. SOURCE: no module of the product (packages/) that imports std.keychain calls its use or
#      create. The generated smoke module (build/smoke/keychain.tk, under build/, not
#      tracked) is the one place they appear.
#   2. OBJECTS: no object on the production link line (the main, the tree's objects, ooke's)
#      has an undefined reference to the runtime's keychain_use or keychain_create; the smoke
#      module's object does (the positive control, so the check cannot pass by looking at
#      nothing).
#   3. BINARIES: the production binary's core.storage.keychain has no smokeselect; the smoke
#      binary's does.
#
# The toke C runtime is linked whole into both binaries, so keychain_use is DEFINED in the
# production binary; what matters is that nothing in it calls it, which is what 2 and 3 check.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OBJROOT="$ROOT/packages/browser/build"
fail=0
ok() { echo "  ok   $1"; }
bad() { echo "  FAIL $1" >&2; fail=1; }

# 1. Sources.
importers=$(grep -rlE '^i=[a-z0-9_]+:std\.keychain;' "$ROOT/packages" --include='*.tk' 2>/dev/null \
  | grep -v '/build/' | sort)
n=0
for f in $importers; do
  n=$((n+1))
  alias=$(sed -nE 's/^i=([a-z0-9_]+):std\.keychain;.*/\1/p' "$f")
  if grep -qE "(^|[^a-z0-9_])$alias\.(use|create)\(" "$f"; then
    bad "$(echo "$f" | sed "s|$ROOT/||") calls keychain.use or keychain.create (as $alias.use/$alias.create)"
  fi
done
if [ "$n" -gt 0 ] && [ "$fail" -eq 0 ]; then
  ok "none of the $n product modules importing std.keychain calls keychain.use or keychain.create"
elif [ "$n" -eq 0 ]; then
  bad "no product module imports std.keychain — the check would see nothing"
fi

# 2 and 3 need a build.
MAINO="$OBJROOT/main.ll.o"; SMOKEO="$OBJROOT/smoke/core_storage_keychain.o"
if [ ! -f "$MAINO" ] || [ ! -f "$SMOKEO" ] || [ ! -x "$OBJROOT/loke" ] || [ ! -x "$OBJROOT/loke-smoke" ]; then
  bad "no build to check: run scripts/build_loke.sh (needs $MAINO, $SMOKEO, build/loke and build/loke-smoke)"
  exit 1
fi
refs() { nm -u "$1" 2>/dev/null | grep -E '^_(tk_)?keychain_(use|create)(_w)?$' || true; }
smokerefs=$(refs "$SMOKEO")
if echo "$smokerefs" | grep -q keychain_use && echo "$smokerefs" | grep -q keychain_create; then
  ok "the smoke keychain module's object references keychain_use and keychain_create (positive control)"
else
  bad "the smoke module's object does not reference keychain_use/keychain_create — the check would see nothing: [$smokerefs]"
fi
n=0; hits=""
for o in "$MAINO" $(find "$OBJROOT/ooke" -name '*.o') $(find "$ROOT/build/ooke-objs" -name '*.o' ! -name 'handlers.o' 2>/dev/null); do
  n=$((n+1))
  r=$(refs "$o"); [ -n "$r" ] && hits="$hits $o($r)"
done
if [ -z "$hits" ] && [ "$n" -gt 100 ]; then
  ok "none of the $n objects on the production link line references keychain_use or keychain_create"
else
  bad "production objects referencing the smoke keychain calls (of $n checked):$hits"
fi
if nm "$OBJROOT/loke" | grep -q '_core_storage_keychain_smokeselect'; then bad "the production binary contains smokeselect"
else ok "the production binary has no smokeselect"; fi
if nm "$OBJROOT/loke-smoke" | grep -q '_core_storage_keychain_smokeselect'; then ok "the smoke binary has it"
else bad "the smoke binary has no smokeselect: it is not the smoke build"; fi

[ "$fail" -eq 0 ] && echo "check_smoke_keychain: OK — the production binary has no path to the smoke keychain (X8.9)" \
  || { echo "check_smoke_keychain: FAILED (X8.9)" >&2; exit 1; }
