#!/bin/sh
# check_keychain_guard.sh — the keychain guard in run_tests.sh, tested against probes (X8.10).
#
# run_tests.sh fails a test that writes to the user's login keychain (X8.7) unless the test
# binary imports no keychain symbol, in which case it is exempt and says so (X8.10). This runs
# run_tests.sh itself over three probe tests (tests/fixtures/kcguard/), with the guard pointed,
# through LOKE_KEYCHAIN_GUARD_FILES, at a THROWAWAY keychain file and a plain file. The login
# keychain is never touched: the probes write only to those two files.
#
#   probe_setup      makes the throwaway keychain (std.keychain.create; not on any search list)
#   probe_writes     imports the keychain and writes an item to the throwaway keychain on every
#                    run: the guard must FAIL it (KEYCHAIN), though its own exit is 0
#   probe_nokeychain imports no keychain symbol and appends to the plain watched file: the guard
#                    must EXEMPT it (KC-EXEMPT, KEYCHAIN~) and pass it
#
# Exit 0 only if all three outcomes are as stated. Needs the same environment as run_tests.sh
# (TOKE_DIR, BUILDDIR, a built tree).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FIX="$ROOT/tests/fixtures/kcguard"
WORK=$(mktemp -d "${TMPDIR:-/tmp}/kcguard.XXXXXX")
trap 'rm -rf "$WORK"' EXIT INT TERM
export KCGUARD_FILE="$WORK/guard.keychain-db" KCGUARD_TOUCH="$WORK/touch.txt"
: > "$KCGUARD_TOUCH"

mkdir -p "$WORK/setup" "$WORK/probes"
cp "$FIX/probe_setup.tk" "$WORK/setup/test_kcguard_setup.tk"
cp "$FIX/probe_writes.tk" "$WORK/probes/test_kcguard_writes.tk"
cp "$FIX/probe_nokeychain.tk" "$WORK/probes/test_kcguard_nokeychain.tk"

# The setup run watches only the plain file, so the keychain's creation is not judged.
LOKE_KEYCHAIN_GUARD_FILES="$KCGUARD_TOUCH" "$ROOT/scripts/run_tests.sh" "$WORK/setup" > "$WORK/setup.log" 2>&1
if [ ! -f "$KCGUARD_FILE" ]; then
  echo "check_keychain_guard: FAILED — the throwaway keychain was not created" >&2
  cat "$WORK/setup.log" >&2
  exit 1
fi

LOKE_KEYCHAIN_GUARD_FILES="$KCGUARD_FILE $KCGUARD_TOUCH" "$ROOT/scripts/run_tests.sh" "$WORK/probes" > "$WORK/probes.log" 2>&1
fail=0
expect() {  # $1 description, $2 pattern that must appear in the run's output
  if grep -qE "$2" "$WORK/probes.log"; then echo "  ok   $1"; else echo "  FAIL $1" >&2; fail=1; fi
}
expect "a binary that imports the keychain and writes to the watched keychain is failed" \
  '^KEYCHAIN +[^ ]*test_kcguard_writes\.tk'
if grep -qE '^(PASS|KC-EXEMPT) +[^ ]*test_kcguard_writes\.tk' "$WORK/probes.log"; then
  echo "  FAIL the keychain-writing probe was passed or exempted" >&2; fail=1
fi
expect "a binary that imports no keychain symbol is exempted, and the exemption is printed" \
  '^KC-EXEMPT +[^ ]*test_kcguard_nokeychain\.tk \(imports no keychain symbol'
expect "a change to the watched file during its run is printed, not counted" \
  '^KEYCHAIN~ +[^ ]*test_kcguard_nokeychain\.tk'
expect "and it passes" '^PASS +[^ ]*test_kcguard_nokeychain\.tk'
expect "the run reports how many binaries were exempt" '^Keychain guard: 1 of 2 test binaries exempt'
if [ "$fail" -ne 0 ]; then
  echo "--- run_tests.sh output ---" >&2; cat "$WORK/probes.log" >&2
  echo "check_keychain_guard: FAILED" >&2
  exit 1
fi
echo "check_keychain_guard: OK — the guard fails a keychain-importing writer and exempts, loudly, a binary that imports none (X8.10)"
