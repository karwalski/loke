#!/usr/bin/env bash
# quality-gate.sh — run the real checks, in order, and stop at the first failure.
#
# This script previously reported "Gate passed" with all four steps green, in
# about one second, on a tree where 294 of 532 files did not type-check and the
# build refused to link. Every step tested `command -v ooke` and fell through to
# a no-op branch, because the binary is named ooke-toke, not ooke. The build
# fallback additionally checked for directories in the legacy src/ tree, so it
# would have kept passing if every real module were deleted.
#
# A gate that cannot fail is worse than no gate, because it gets cited. This one
# calls the actual scripts and has no fallbacks: if a tool is missing, that is a
# failure, not a reason to skip the step.
#
# Usage:
#   ./scripts/quality-gate.sh              # run every step
#   ./scripts/quality-gate.sh --step build # run one step
#   ./scripts/quality-gate.sh --from test  # run from a step onwards
#   ./scripts/quality-gate.sh --list       # show the steps
#
# Exit codes:
#   0  every step run passed
#   1  a step failed
#   2  usage error

set -uo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

RED=$'\033[0;31m'; GREEN=$'\033[0;32m'; YELLOW=$'\033[0;33m'; DIM=$'\033[2m'; NC=$'\033[0m'

STEPS=(toolchain checks build test)
STEP_FILTER=""
FROM_STEP=""

usage() { sed -n '2,25p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --step) STEP_FILTER="${2:-}"; shift 2 ;;
    --from) FROM_STEP="${2:-}"; shift 2 ;;
    --list) printf '%s\n' "${STEPS[@]}"; exit 0 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

for named in "$STEP_FILTER" "$FROM_STEP"; do
  [[ -z "$named" ]] && continue
  found=0
  for s in "${STEPS[@]}"; do [[ "$s" == "$named" ]] && found=1; done
  if [[ "$found" -eq 0 ]]; then
    echo "unknown step: $named (known: ${STEPS[*]})" >&2
    exit 2
  fi
done

should_run() {
  local step="$1"
  if [[ -n "$STEP_FILTER" ]]; then
    [[ "$step" == "$STEP_FILTER" ]]
    return
  fi
  if [[ -n "$FROM_STEP" ]]; then
    local reached=0
    for s in "${STEPS[@]}"; do
      [[ "$s" == "$FROM_STEP" ]] && reached=1
      [[ "$s" == "$step" ]] && { [[ "$reached" -eq 1 ]]; return; }
    done
  fi
  return 0
}

RAN=0
run_step() {
  local step="$1" label="$2"; shift 2
  should_run "$step" || return 0
  RAN=1
  printf '%s\n' "${DIM}── ${label}${NC}"
  local start=$SECONDS
  if "$@"; then
    printf '%s[ok]%s   %-22s %ss\n\n' "$GREEN" "$NC" "$label" "$((SECONDS - start))"
    return 0
  fi
  printf '%s[FAIL]%s %-22s %ss\n' "$RED" "$NC" "$label" "$((SECONDS - start))"
  printf '%sGate failed at: %s%s\n' "$RED" "$label" "$NC"
  exit 1
}

# Run a test command: its last three lines when it passes, everything it printed when it fails,
# so the log names the failing test. Returns the command's own status.
brief_on_pass() {
  local out rc
  out=$("$@" 2>&1)
  rc=$?
  if [[ "$rc" -eq 0 ]]; then
    tail -3 <<<"$out" >&2
  else
    printf '%s\n' "$out" >&2
  fi
  return "$rc"
}

# --- Steps ---------------------------------------------------------------

step_toolchain() {
  [[ -x ./scripts/check_toolchain.sh ]] || { echo "scripts/check_toolchain.sh missing or not executable" >&2; return 1; }
  ./scripts/check_toolchain.sh
}

# Cheap checks that do not need the compiler. Each must fail loudly.
step_checks() {
  local failed=0

  if [[ -f benchmarks/lib/result.py ]]; then
    echo "  measurement result sink self-test"
    python3 -m benchmarks.lib.result >/dev/null || { echo "  result sink self-test failed" >&2; failed=1; }
    # VM1.3: the BCa interval against scipy's (frozen values, and live where scipy is
    # installed), the exhaustive bootstrap, and the rule that a timed or model measurement
    # is never recorded from one run.
    echo "  BCa interval and repetition rule (benchmarks/lib/test_result.py)"
    brief_on_pass python3 -m unittest -q benchmarks.lib.test_result \
      || { echo "  benchmarks/lib/test_result.py failed" >&2; failed=1; }
  fi

  # VM1.3b: benchmarks/ad13/run.py --record, end to end on stubbed services: every row carries
  # the BCa interval of the kept runs, unwidened, and one whose mean falls outside it is refused.
  if [[ -f benchmarks/ad13/test_run.py ]]; then
    echo "  AD1.3 recording path (benchmarks/ad13/test_run.py)"
    brief_on_pass python3 -m unittest -q benchmarks.ad13.test_run \
      || { echo "  benchmarks/ad13/test_run.py failed" >&2; failed=1; }
  fi

  # CB1.2-CB1.5: the correctness-benchmark harness (benchmarks/cb1/), on synthetic fixture items
  # with a fake model and executor: scoring, gold executability, void conditions, paired
  # McNemar statistics. No model runs and nothing leaves the machine.
  if [[ -d benchmarks/cb1 ]]; then
    echo "  CB1 correctness-benchmark harness (benchmarks/cb1/test_*.py)"
    brief_on_pass python3 -m unittest discover -q -s benchmarks/cb1 -t . \
      || { echo "  benchmarks/cb1 tests failed" >&2; failed=1; }
  fi

  # EM1.2 and PL1.4: Anonymeter's estimator (Eq. 1 and 3, read from the paper) and the low-FPR
  # operating point; the dose-response harness on a small population; the linkage harness on its
  # test-fake attacker. None of these runs a model, and none produces a published figure.
  for t in benchmarks.lib.test_attack_stats benchmarks.exposure.test_run benchmarks.linkage.test_run; do
    if [[ -f "$(echo "$t" | tr . /).py" ]]; then
      echo "  $t"
      brief_on_pass python3 -m unittest -q "$t" \
        || { echo "  $t failed" >&2; failed=1; }
    fi
  done

  # X8.13: the privacy-filter sidecar binds without HTTPServer's reverse-DNS lookup of its
  # address (35 s on the GitHub macOS runner), proved with socket.getfqdn replaced by one that
  # fails or stalls, so the result does not depend on this machine's resolver. transformers is
  # stubbed: no model is loaded.
  if [[ -f packages/privacy-filter/test_server.py ]]; then
    echo "  privacy-filter sidecar listens without a name lookup (packages/privacy-filter/test_server.py)"
    brief_on_pass python3 packages/privacy-filter/test_server.py \
      || { echo "  packages/privacy-filter/test_server.py failed" >&2; failed=1; }
  fi

  if [[ -x ./scripts/check_claims.py ]] || [[ -f ./scripts/check_claims.py ]]; then
    echo "  claims register"
    python3 ./scripts/check_claims.py --check || failed=1
  fi

  # VM1.3a: check_claims.py traces other pages' figures to metrics-baseline.md; this traces each
  # figure in metrics-baseline.md to the recorded row it was read from (benchmarks/evidence/ledger.jsonl),
  # re-validated, with matching value, N and BCa interval. A figure typed in by hand fails here.
  if [[ -f ./scripts/check_figure_evidence.py ]]; then
    echo "  every published figure cites a recorded row"
    python3 ./scripts/check_figure_evidence.py || failed=1
    brief_on_pass python3 -m unittest -q benchmarks.lib.test_evidence \
      || { echo "  benchmarks/lib/test_evidence.py failed" >&2; failed=1; }
  fi

  # The register's own arithmetic. check_claims.py verifies that a verified claim carries an
  # evidence pointer and that every figure traces to metrics-baseline.md; it does not add the
  # verdicts up. On 2026-09-23 the hand-written Summary read verified 33 / total 95 while the
  # rows said 34 / 97, and two of its five numbers had been wrong before that session's edits.
  # In a document whose purpose is to stop the project overstating itself, the table a reader
  # is most likely to quote was the one with nothing checking it. Same conclusion as RV1.7
  # reached for the backlog: derive it.
  if [[ -f ./scripts/gen_claims_summary.py ]]; then
    echo "  the claims register's Summary is derived from its rows"
    python3 ./scripts/gen_claims_summary.py --check || failed=1
  fi

  # GA5.1 — a SQL time function stored as TEXT. Eleven sites in seven modules, by three
  # separate mechanisms: bound as a parameter (`@(..., "now()")`), quoted inside the statement
  # (`VALUES (?,?,'now()')`), and assigned straight to a struct field. A bound parameter is a
  # value and is never evaluated; a quoted string in SQL is a string.
  #
  # packages/moke joined the roots when it compiled (F10.23h fixed its ten sites; MK21.13).
  #
  # Two of these did real damage rather than storing a useless column:
  # governance/monitoring filtered `created_at >= datetime('now','-N days')` against a column
  # of literal `now()`, so every trend window returned nothing for every model, always; and
  # memory/storage stamped every drawer and closet identically, which is why memory decay had
  # nothing to age.
  if [[ -f ./scripts/find_sql_literal_now.py ]]; then
    echo "  no SQL time function is stored as text"
    python3 ./scripts/find_sql_literal_now.py --check \
      packages/core packages/shared packages/browser packages/moke >/dev/null \
      || { python3 ./scripts/find_sql_literal_now.py \
             packages/core packages/shared packages/browser packages/moke >&2
           failed=1; }
  fi

  # `~` is not expanded by toke's path layer. Measured: file.exists("~/.loke/x") is false for a
  # file that exists, and file.appendline to a `~/` path writes nothing at all — neither to
  # $HOME nor to a literal `~` directory.
  #
  # 29 literals in this repo began with `~/`. The two that mattered: shared/log.tk appended
  # every log line to "~/.loke/loke.log", so LOKE HAS NEVER WRITTEN A LOG FILE at any level;
  # and three call sites loaded "~/.loke/config.toml", so a user's configuration was never
  # read — compounded by T-18, which meant the fallback to defaults could not run either.
  #
  # Gated on the built trees plus cli/mcp-broker/mcp-toke. moke has one more and legacy src/
  # has three; both are filed rather than gated, because neither tree is in a state where a
  # gate failure would tell anyone anything new.
  # T-26 — `x.field == v` as a STATEMENT. toke has no assignment to a struct field, and
  # E2002's advice for the parse error is to "use ==", which turns it into a legal expression
  # whose value is discarded. 21 sites in 6 modules, every one silent: the gateway kill switch
  # logged "activated" and left the flag false; the decision trace recorded nothing;
  # agents/registry's enable and disable returned $ok(0) for work they had not done.
  #
  # No existing check covered this. find_field_matches.py sounds like it would and does not —
  # that one is a `mt` over a struct field with 3+ arms (T-2).
  # A table named in SQL that nothing creates. Every read against one fails, and the row
  # accessors map a failed read to 0 or "" (LS1.1i), so the data is silently always empty.
  # Found five on 2026-09-24: memory_graph_entities, memory_graph_relations, memory_settings
  # (M1.7's remaining three), metrics_raw (DA1.2 — so no metric event was ever stored) and
  # compliance_events (so a policy-violation rate was always 0%, the most flattering possible
  # number). scripts/known-tables.txt carries the two deliberate exceptions with their reasons.
  # `toke --lint` has rules for real defects and NOTHING in this repo ran it. Measured
  # 2026-09-24: 3,287 diagnostics over 454 files, including 61 sites of
  # "result discarded — write x=x.push(...)" — the T-24 class this session had been finding by
  # hand, one module at a time, from failing tests. Ten were in the built trees, and every one
  # was a silently empty collection: a model download that reported no progress or outcome, L3
  # deep memory contributing nothing to any context, and a `ps` parse that never read a pid or a
  # CPU figure for any process.
  #
  # Only the defect-class rules fail. The 1,619 style diagnostics (concat nesting, unused
  # imports) are counted and printed — they are LS1.2/LS1.3/LS1.4's work, and failing on them
  # today would mean the gate is switched off. moke and legacy src/ are out of scope for the
  # same reason as the other sweeps: MK21.16 and the F10.12 decision.
  if [[ -f ./scripts/check_lint_rules.py ]]; then
    echo "  no defect-class lint rule fires"
    python3 ./scripts/check_lint_rules.py --check \
      packages/core packages/shared packages/browser >/dev/null \
      || { python3 ./scripts/check_lint_rules.py \
             packages/core packages/shared packages/browser >&2
           failed=1; }
    # The style count also ratchets: it may fall, it must not rise. Floor in baselines/lint.json,
    # which is committed — unlike build/, so it survives a clone and can therefore actually fail.
  fi

  # T-27 — comments NEST, so one stray open-paren-star inside a comment swallows the rest of the
  # file. The module still TYPE-CHECKS; what is lost is every declaration after the comment, and
  # it surfaces somewhere else as "module X has no exported member Y".
  #
  # Documented as T-27 for weeks with nothing detecting it, and on 2026-09-24 it cost two build
  # cycles in ten minutes: a comment in core/storage/db.tk containing a SQL aggregate written with
  # a star broke fourteen call sites across six modules, and then the paragraph written to explain
  # that contained the sequence twice while describing it.
  #
  # The check reports a file that ENDS at comment depth > 0. Balanced nesting is legal and is not
  # flagged — several comments here quote defective code that itself contains a comment.
  if [[ -f ./scripts/find_nested_comment_open.py ]]; then
    echo "  every comment closes"
    python3 ./scripts/find_nested_comment_open.py --check packages src >/dev/null \
      || { python3 ./scripts/find_nested_comment_open.py packages src >&2
           failed=1; }
  fi

  if [[ -f ./scripts/find_uncreated_tables.py ]]; then
    echo "  every table referenced in SQL is created somewhere"
    python3 ./scripts/find_uncreated_tables.py --check \
      packages/core packages/shared packages/browser >/dev/null \
      || { python3 ./scripts/find_uncreated_tables.py \
             packages/core packages/shared packages/browser >&2
           failed=1; }
  fi

  # GA5.18. std.db.exec discards prepare_v2's tail pointer, so a two-statement string applies
  # statement one and reports success for both. Found when a migration created its table and
  # silently skipped its index.
  if [[ -f ./scripts/find_multistatement_exec.py ]]; then
    echo "  every db.exec applies exactly one statement"
    python3 ./scripts/find_multistatement_exec.py --check packages tests >/dev/null \
      || { python3 ./scripts/find_multistatement_exec.py packages tests >&2
           failed=1; }
  fi

  if [[ -f ./scripts/find_discarded_field_compare.py ]]; then
    echo "  no struct-field comparison used as a statement"
    python3 ./scripts/find_discarded_field_compare.py --check \
      packages/core packages/shared packages/browser packages/cli \
      packages/mcp-broker packages/mcp-toke packages/moke >/dev/null \
      || { python3 ./scripts/find_discarded_field_compare.py \
             packages/core packages/shared packages/browser packages/cli \
             packages/mcp-broker packages/mcp-toke packages/moke >&2
           failed=1; }
  fi

  # F10.8 — loke uses four ooke modules and five functions, each at the pinned signature,
  # and its templates use only directives and filters the pinned engine implements (an
  # unknown one rendered as nothing at rc.2; 3.0.0 answers $tplerr, O-4).
  if [[ -f ./scripts/check_ooke_surface.py ]]; then
    echo "  loke's ooke surface is the measured one, and its templates are templates the pinned ooke reads"
    python3 ./scripts/check_ooke_surface.py --check >/dev/null \
      || { python3 ./scripts/check_ooke_surface.py >&2; failed=1; }
  fi

  # F10.15a — one prefix for page modules, derived from the path, so the generated
  # _handlers.tk cannot import two spellings of the same kind of module.
  if [[ -f ./scripts/check_page_module_names.py ]]; then
    echo "  every page module is named after its path"
    python3 ./scripts/check_page_module_names.py --check >/dev/null \
      || { python3 ./scripts/check_page_module_names.py >&2; failed=1; }
  fi

  if [[ -f ./scripts/find_tilde_path.py ]]; then
    echo "  no unexpanded \`~/\` path literal"
    python3 ./scripts/find_tilde_path.py --check \
      packages/core packages/shared packages/browser packages/cli \
      packages/mcp-broker packages/mcp-toke packages/moke >/dev/null \
      || { python3 ./scripts/find_tilde_path.py \
             packages/core packages/shared packages/browser packages/cli \
             packages/mcp-broker packages/mcp-toke packages/moke >&2
           failed=1; }
  fi

  if [[ -f ./scripts/find_nowunix_as_int.py ]]; then
    echo "  no str.nowunix() used as a number"
    python3 ./scripts/find_nowunix_as_int.py --check packages tests >/dev/null \
      || { python3 ./scripts/find_nowunix_as_int.py packages tests >&2; failed=1; }
  fi

  if [[ -f ./scripts/find_wait_before_read.py ]]; then
    echo "  no child process is waited for before its output is read"
    python3 ./scripts/find_wait_before_read.py --check packages >/dev/null \
      || { python3 ./scripts/find_wait_before_read.py packages >&2; failed=1; }
  fi

  if [[ -f ./scripts/find_empty_array_sentinel.py ]]; then
    echo "  no spawn failure hidden behind \`h == @()\` or a non-NULL error handle (F10.44)"
    python3 ./scripts/find_empty_array_sentinel.py --check packages tests scripts >/dev/null \
      || { python3 ./scripts/find_empty_array_sentinel.py packages tests scripts >&2; failed=1; }
  fi

  if [[ -f ./scripts/find_interp_abi_str.py ]]; then
    echo "  no std.str result interpolated as an address"
    python3 ./scripts/find_interp_abi_str.py --check packages tests >/dev/null \
      || { python3 ./scripts/find_interp_abi_str.py packages tests >&2; failed=1; }
  fi

  if [[ -f ./scripts/find_json_untyped.py ]]; then
    echo "  no new call to std.json's untyped ABI helpers (LS1.1w)"
    python3 ./scripts/find_json_untyped.py --check packages >/dev/null \
      || { python3 ./scripts/find_json_untyped.py packages >&2; failed=1; }
  fi

  if [[ -f ./scripts/check_retired_models.py ]]; then
    echo "  no retired Anthropic model id in product code (F5.11b)"
    python3 ./scripts/check_retired_models.py --check packages >/dev/null \
      || { python3 ./scripts/check_retired_models.py packages >&2; failed=1; }
  fi

  if [[ -f ./scripts/check_loopback_binds.py ]]; then
    echo "  every listener is bound to loopback, and [server] host is explicit (GA2.5)"
    python3 ./scripts/check_loopback_binds.py --check packages src >/dev/null \
      || { python3 ./scripts/check_loopback_binds.py packages src >&2; failed=1; }
  fi

  # BG1.4: window.LOKE_URL is '' when moke's own origin answers for loke, and `||` took that
  # as missing, so every page sent loke's requests cross-origin anyway.
  if [[ -f ./scripts/check_loke_url.py ]]; then
    echo "  no moke page reads window.LOKE_URL by truthiness (BG1.4)"
    python3 ./scripts/check_loke_url.py --check packages/moke >/dev/null \
      || { python3 ./scripts/check_loke_url.py packages/moke >&2; failed=1; }
  fi

  # BG1.5: moke reaches loke with no Origin, which loke allows, so a moke route that forwards
  # without loke's own refusal first lets any page drive loke through moke.
  if [[ -f ./scripts/check_moke_origin.py ]]; then
    echo "  every moke API route, and every moke route that reaches loke, refuses a foreign page first (BG1.5)"
    python3 ./scripts/check_moke_origin.py --check packages/moke >/dev/null \
      || { python3 ./scripts/check_moke_origin.py packages/moke >&2; failed=1; }
  fi

  # F3b.12: the privacy-filter sidecar and mcp-toke both defaulted to 11435, so only one could
  # bind and the privacy-filter layer could post the prompt to mcp-toke. Each default is a
  # literal in its own file; this reads them all and fails on a shared one.
  if [[ -f ./scripts/check_default_ports.py ]]; then
    echo "  no two services share a default port (F3b.12)"
    python3 ./scripts/check_default_ports.py >/dev/null 2>&1 \
      || { python3 ./scripts/check_default_ports.py >&2; failed=1; }
  fi

  # F3b.11: docs/privacy-filters.md documents only privacy config keys the code reads, and
  # every key and consensus strategy the code accepts is documented.
  if [[ -f ./scripts/check_privacy_doc_keys.py ]]; then
    echo "  the privacy-filter document's config keys are the ones the code reads (F3b.11)"
    python3 ./scripts/check_privacy_doc_keys.py >/dev/null 2>&1 \
      || { python3 ./scripts/check_privacy_doc_keys.py >&2; failed=1; }
  fi

  if [[ -f ./scripts/check_moke_estimates.sh ]]; then
    echo "  moke invents no token count or saving (GA1.5c)"
    bash ./scripts/check_moke_estimates.sh >/dev/null \
      || { bash ./scripts/check_moke_estimates.sh >&2; failed=1; }
  fi

  if [[ -x ./scripts/check_backlog.py ]] || [[ -f ./scripts/check_backlog.py ]]; then
    echo "  backlog schema and generated SUMMARY"
    python3 ./scripts/check_backlog.py --check || failed=1
  fi

  # The hook must be INSTALLED, not merely present in the tree. X4.2 was marked Done
  # claiming a pre-push hook was in place while .git/hooks held only .sample files, and
  # nothing could have revealed that from the repository. So the gate asserts the
  # configuration, not the file.
  echo "  git hooks are installed"
  # An absolute path to a githooks directory is accepted as well as the relative one: the
  # agent-worktree tooling rewrites core.hooksPath to the main checkout's absolute path so
  # the hooks run in every worktree, and that is installed, not missing. What is checked is
  # that the configured directory is a githooks directory holding this repo's hooks.
  hookspath="$(git config --get core.hooksPath 2>/dev/null || true)"
  hooksok=0
  if [[ "$hookspath" == "githooks" ]]; then hooksok=1; fi
  if [[ "$hookspath" == /*/githooks && -d "$hookspath" ]] \
     && diff -rq "$hookspath" githooks >/dev/null 2>&1; then hooksok=1; fi
  if [[ "$hooksok" -ne 1 ]]; then
    echo "    core.hooksPath is not set to githooks — run scripts/install-hooks.sh" >&2
    echo "    A hook that is not installed is documentation. X4.2 shipped as exactly that." >&2
    failed=1
  fi

  # Unexplained deletions in the commits not yet pushed. 09b0a67 cut a 240-line request
  # handler to 79 inside a mechanical sweep, removing response restoration, policy
  # evaluation and audit logging, and never mentioned the file — three stories were
  # recorded as "never implemented" for a day as a result.
  if [[ -f ./scripts/check_sweep_commit.py ]]; then
    echo "  every large deletion is named in its commit message"
    if _sweep_base=$(git rev-parse --abbrev-ref '@{u}' 2>/dev/null); then
      python3 ./scripts/check_sweep_commit.py --range "$_sweep_base..HEAD" || failed=1
    else
      echo "    no upstream branch; nothing to compare against."
    fi
  fi

  # X7.3 — a test that re-declares its subject is a gate failure, PER DIRECTORY.
  #
  # Turning this on repo-wide only after X7.2 finishes would leave it unenforced for
  # exactly the period in which the stub count could grow back. The script carries an
  # ENFORCED list; a directory joins it the moment it reaches zero and never leaves.
  # scripts/known-defects.txt is the shrinking allowlist, story ID required.
  if [[ -f ./scripts/check_test_stubs.py ]]; then
    echo "  enforced test directories exercise production code"
    python3 ./scripts/check_test_stubs.py --check || failed=1
  fi

  if [[ -f tests/fixtures/pii-corpus/generate.py ]]; then
    # Written, not only verified (RG1.7): corpus.jsonl is gitignored, and the recall tests
    # read it, so a corpus left over from an older generator would be scored instead of
    # the committed one. The generator verifies the spans before it writes.
    echo "  PII corpus spans verify, and corpus.jsonl is regenerated"
    python3 tests/fixtures/pii-corpus/generate.py >/dev/null \
      || { echo "  corpus span verification failed — every recall figure computed" \
                "from it would be wrong" >&2; failed=1; }
  fi

  # RG1.7 (4), RG1.7a (6): score_patterns.py mirrors regex.tk's post-match steps in Python, so
  # it is held to the compiled detector: its predicates answer the toke tests' vectors, and on
  # this corpus its figures equal test_detection_recall.tk's.
  if [[ -f tests/fixtures/pii-corpus/test_score_patterns.py ]]; then
    echo "  the Python corpus scorer agrees with the compiled regex layer"
    brief_on_pass python3 tests/fixtures/pii-corpus/test_score_patterns.py \
      || { echo "  tests/fixtures/pii-corpus/test_score_patterns.py failed" >&2; failed=1; }
  fi

  # T15.8: the browser test runner for the nine MK9 JS utilities, run in headless Chrome.
  # 106 assertions. It existed and nothing ran it.
  if [[ -f packages/moke/static/js/tests/test-runner.html ]] && command -v node >/dev/null \
     && [[ -x "${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}" ]]; then
    echo "  MK9 JS utilities pass in a browser"
    node scripts/lib/ui_check.mjs "file://$PWD/packages/moke/static/js/tests/test-runner.html" \
      tests/ui/mk9_js_runner.json >/dev/null || { echo "  MK9 JS utility tests FAILED" >&2; failed=1; }
  fi

  if [[ -f packages/moke/static/js/tests/test-moke-provenance.js ]] && command -v node >/dev/null; then
    echo "  card provenance vocabulary"
    node packages/moke/static/js/tests/test-moke-provenance.js >/dev/null \
      || { echo "  provenance tests failed — a card could claim a number it did not compute" >&2; failed=1; }
  fi

  if [[ -f packages/moke/static/js/tests/test-moke-flow.js ]] && command -v node >/dev/null; then
    echo "  demo flow interpreter"
    node packages/moke/static/js/tests/test-moke-flow.js >/dev/null \
      || { echo "  flow tests failed — a walkthrough step could show the wrong instruction" >&2; failed=1; }
  fi

  if [[ -f packages/moke/static/js/tests/test-moke-pii-lock.js ]] && command -v node >/dev/null; then
    echo "  the schema panel's PII lock holds every declared column and no date or id (MK20.3b)"
    node packages/moke/static/js/tests/test-moke-pii-lock.js >/dev/null \
      || { node packages/moke/static/js/tests/test-moke-pii-lock.js >&2
           echo "  the PII lock dropped a declared column or locked a column it should not" >&2; failed=1; }
  fi

  if [[ -f packages/moke/static/js/tests/test-moke-relationships.js ]] && command -v node >/dev/null; then
    echo "  cross-dataset joins hold against real columns"
    node packages/moke/static/js/tests/test-moke-relationships.js >/dev/null \
      || { echo "  a declared join names a column the data does not have" >&2; failed=1; }
  fi

  if [[ -f packages/moke/static/js/tests/test-moke-savings.js ]] && command -v node >/dev/null; then
    echo "  moke's savings ledger records only loke's measurements (GA1.5c)"
    node packages/moke/static/js/tests/test-moke-savings.js >/dev/null \
      || { echo "  savings ledger tests failed — moke would show a saving nothing measured" >&2; failed=1; }
  fi

  if [[ -f packages/moke/static/js/tests/test-moke-proxy.js ]] && command -v node >/dev/null; then
    echo "  every remote fetch in moke goes through its own /api/proxy (MK19.9)"
    node packages/moke/static/js/tests/test-moke-proxy.js >/dev/null \
      || { node packages/moke/static/js/tests/test-moke-proxy.js >&2
           echo "  a call site bypasses moke-proxy.js or still targets loke's port" >&2; failed=1; }
  fi

  if [[ -f packages/moke/static/js/tests/test-moke-connections.js ]] && command -v node >/dev/null; then
    echo "  the connection modules are mounted, proxied, and load through MokeActive (MK19.8)"
    node packages/moke/static/js/tests/test-moke-connections.js >/dev/null \
      || { node packages/moke/static/js/tests/test-moke-connections.js >&2
           echo "  a connection module is unmounted, bypasses the proxy, or loads outside MokeActive.load" >&2; failed=1; }
  fi

  # Two checks for the defect class MK20.4 fixed: presentation mode rendered
  # Math.random() figures under a "computed locally" caption, because the NC1.5
  # rule lived in one template and it had no access to it.
  echo "  presentation mode invents no figures"
  if grep -n 'Math\.random' packages/moke/templates/presentation.tkt 2>/dev/null | grep .; then
    echo "  presentation.tkt must not generate figures. It has no legitimate use for" >&2
    echo "  Math.random: no ids, no jitter, no shuffling. Slides come from the DDL." >&2
    failed=1
  fi

  echo "  provenance rule has one definition"
  dupes=$(grep -l 'function cardState\|function setProvenance\|function stripUnverifiedValues' \
          packages/moke/templates/*.tkt 2>/dev/null | head -3)
  if [[ -n "$dupes" ]]; then
    printf '%s\n' "$dupes"
    echo "  the templates above define provenance helpers locally. There must be one" >&2
    echo "  definition, in static/js/moke-provenance.js, or they drift and a page" >&2
    echo "  without the rule renders numbers nobody computed." >&2
    failed=1
  fi

  if [[ -f benchmarks/toon/run.py ]]; then
    # Print the harness's own summary rather than swallowing it: the self-test
    # passes both when the token guards ran and when they were skipped for want of a
    # tokeniser, and those are different facts about this run.
    echo "  serialisation baseline harness"
    if toon_out=$(python3 benchmarks/toon/run.py --self-test 2>&1); then
      echo "    ${toon_out##*$'\n'}"
    else
      printf '%s\n' "$toon_out" >&2
      echo "  the token harness no longer measures correctly, so every ratio it" >&2
      echo "  produced is suspect" >&2
      failed=1
    fi
  fi

  if [[ -f tests/fixtures/adversarial/score.py ]]; then
    echo "  adversarial corpus scorer discriminates"
    python3 tests/fixtures/adversarial/score.py --self-test >/dev/null \
      || { echo "  adversarial scorer self-test failed — the instrument no longer" \
                "discriminates, so any figure it produced would be meaningless" >&2; failed=1; }
  fi

  if [[ -f tests/fixtures/bank-statements/generate.py ]]; then
    echo "  bank statement fixtures reconcile"
    python3 tests/fixtures/bank-statements/generate.py --verify >/dev/null \
      || { echo "  statement fixtures do not reconcile — an import scored against" \
                "them would be scored against a lie" >&2; failed=1; }
  fi

  # MK21.12: the committed CSV, XLSX, PDF and scan fixtures are exactly what the seeded
  # generator writes, read back to their ground truth (the workbook also through toke's
  # std.xlsx when TOKE_DIR is set), still carry their named difficulties, and contain nothing
  # loke's PII patterns or the stricter BSB/account/card checks would flag.
  if [[ -f tests/fixtures/bank-statements/test_fixtures.py ]]; then
    echo "  bank statement fixtures regenerate identically and name no real person"
    brief_on_pass python3 tests/fixtures/bank-statements/test_fixtures.py \
      || { echo "  tests/fixtures/bank-statements/test_fixtures.py failed" >&2; failed=1; }
  fi

  if [[ -f packages/moke/static/js/tests/test-moke-data.js ]] && command -v node >/dev/null; then
    echo "  dataset data layer"
    node packages/moke/static/js/tests/test-moke-data.js >/dev/null \
      || { echo "  data layer tests failed — includes the assertion that a schema" \
                "profile leaks no cell value" >&2; failed=1; }
  fi

  # MK19.1: moke has one dataset store, static/data. The test loads every dataset a page
  # lists through the real data layer; the check fails if a second copy of any dataset
  # (or of its column list) appears anywhere else, which is how the two stores diverged.
  if [[ -f packages/moke/static/js/tests/test-moke-store.js ]] && command -v node >/dev/null; then
    echo "  every dataset moke lists loads from the one store"
    node packages/moke/static/js/tests/test-moke-store.js >/dev/null \
      || { node packages/moke/static/js/tests/test-moke-store.js | grep FAIL >&2; failed=1; }
  fi
  if [[ -f scripts/check_dataset_store.py ]]; then
    echo "  no second copy of a moke dataset (MK19.1)"
    python3 scripts/check_dataset_store.py --check || failed=1
  fi

  if [[ -f scripts/fetch_opendata.py ]]; then
    echo "  pre-baked dashboards reference real columns"
    python3 ./scripts/fetch_opendata.py --validate-dashboards >/dev/null 2>&1 \
      || { echo "  a dashboard references a column or operation that does not exist;" \
                "it would render a blank card with no error" >&2; failed=1; }
  fi

  # Only tracked files matter: the question is whether a fresh clone builds,
  # not what happens to be sitting in the working directory.
  # Known defects are listed explicitly in scripts/known-defects.txt, each with
  # the story that removes it, so tolerated debt stays visible and reviewable
  # rather than being silently excluded here.
  echo "  no hardcoded home directories in tracked files"
  local hits
  hits=$(git ls-files -z 'scripts/*' 'packages/*' 'tests/*' '*.toml' '*.sh' 2>/dev/null \
           | xargs -0 grep -In '/Users/[a-z.]*/' 2>/dev/null \
           | grep -vFf <(grep -v '^#' scripts/known-defects.txt | awk 'NF{print $1}') || true)
  if [[ -n "$hits" ]]; then
    printf '%s\n' "$hits" | sed -n '1,5p'
    echo "  hardcoded home directories found above — a fresh clone must build" >&2
    echo "  (known exceptions are listed in scripts/known-defects.txt)" >&2
    failed=1
  fi

  # The two-line Apache licence header is REQUIRED, not a comment to be removed.
  # It is written in toke's own comment syntax, (* ... *). It used to be written as
  # C-style "//", which the compiler flags W1020 on every line because toke has no
  # C-style comment — 1040 warnings across 521 files, now none.
  # 520 of 692 committed .tk files carry it, and a destructive migration script
  # once stripped it from all of them (F10.6), so this check guards both
  # directions: no stray C-style comments, and no missing licence header.
  #
  # Note also that toke gained (* ... *) block comments on 2026-04-27, so
  # comment-freedom in this repository is a project choice for token density, not
  # a language constraint. Documentation still belongs in .tkc.md companions.
  # Four sweeps for toke defects that compile cleanly and fail at LINK time, in
  # LLVM's words, naming no toke file. Each is documented in
  # docs/upstream/toke-issues.md with a minimal reproduction; until they are fixed
  # upstream these keep them from coming back. Three of the four also catch a silent
  # logic bug of their own — a shadowing `let` is how a broken accumulator looks, and
  # a type name used as a value is how a missing parameter looks.
  #
  # find_err_arm_first is RETIRED from this list (F10.39, 2026-10-01). It caught an INVERSION:
  # at toke 0b0bc4e `mt` bound a result's arms by position, so an `$ok` arm written second ran
  # on failure (T-31), and a user error sum across modules always took the first arm (T-18).
  # toke 3.1.0 binds arms by label (B2, 138.2). Confirmed by probe on 86c432da, not taken on
  # trust: a match on a `i64!$myerr` from another module prints `valid,okfirst=ok
  # valid,errfirst=ok invalid,okfirst=err invalid,errfirst=err`, the arms in either order.
  # The script stays in scripts/ as the record of the 53 sites; the gate no longer runs it.
  for sweep in find_shadowed_lets find_typename_values find_field_matches \
               find_missing_return_semi find_offbyone_loops find_discarded_tail_expr \
               find_discarded_tail_match; do
    if [[ -f "scripts/$sweep.py" ]]; then
      echo "  toke codegen hazard: $sweep"
      python3 "scripts/$sweep.py" --check packages >/dev/null \
        || { python3 "scripts/$sweep.py" packages >&2
             echo "  see docs/upstream/toke-issues.md for why each of these breaks the link" >&2
             failed=1; }
    fi
  done

  # The same class, checked in the emitted IR rather than the source, because the
  # source-side heuristic cannot see every shape toke miscompiles.
  if [[ -f scripts/check_match_labels.py ]] \
     && [[ -d packages/browser/build/ooke ]]; then
    echo "  emitted IR has no duplicate match labels"
    python3 scripts/check_match_labels.py --check >/dev/null \
      || { python3 scripts/check_match_labels.py >&2; failed=1; }
  fi

  if [[ -f scripts/verify_held_changes.py ]]; then
    echo "  held toke changes are an equality-only sweep"
    python3 scripts/verify_held_changes.py --quiet \
      || { echo "  the uncommitted toke work is not what F10.13 claims it is" >&2; failed=1; }
  fi

  echo "  toke source carries its licence header and no C-style comments"
  # docs/upstream/repro-*/ holds minimal reproducers of toke defects, written to be sent
  # upstream as they are; a reproducer may need to contain the defect it demonstrates, and
  # O-1's store.tk is a byte-for-byte copy of ooke's file. Neither rule applies to them.
  stray=$(git ls-files -z '*.tk' ':!docs/upstream/repro-*' 2>/dev/null \
          | xargs -0 grep -ln '^//' 2>/dev/null \
          | while read -r f; do
              grep '^//' "$f" \
                | grep -qv -e 'Copyright 2026 loke contributors' \
                           -e 'SPDX-License-Identifier' && echo "$f"
            done)
  stray=$(printf '%s\n' "$stray" | sed -n '1,5p')
  if [[ -n "$stray" ]]; then
    printf '%s\n' "$stray"
    echo "  C-style comments other than the licence header found above;" >&2
    echo "  documentation belongs in .tkc.md companions" >&2
    failed=1
  fi

  # _archived-tests/ never carried the header, so requiring it there would be a
  # rule invented by this check rather than an invariant of the repository.
  missing=$(git ls-files -z '*.tk' ':!docs/upstream/repro-*' 2>/dev/null \
            | tr '\0' '\n' | grep -v '^_archived-tests/' | tr '\n' '\0' \
            | xargs -0 grep -L 'Copyright 2026 loke contributors' 2>/dev/null \
            | grep -vFf <(grep -v '^#' scripts/known-defects.txt | awk 'NF{print $1}') || true)
  missing=$(printf '%s\n' "$missing" | sed -n '1,5p')
  if [[ -n "$missing" ]]; then
    printf '%s\n' "$missing"
    echo "  toke source above is missing its Apache 2.0 licence header." >&2
    echo "  A migration script deleted it from 520 files once (F10.6); do not" >&2
    echo "  commit that removal. Restore it with: git checkout -- <file>" >&2
    failed=1
  fi

  return "$failed"
}

step_build() {
  [[ -x ./scripts/build_loke.sh ]] || { echo "scripts/build_loke.sh missing or not executable" >&2; return 1; }
  ./scripts/build_loke.sh || return 1

  # F10.23g — loke-cli enters the gate.
  #
  # The tree has built clean and linked for a while (0 compile errors, 0 undefined symbols, a
  # 2 MB binary), and none of that was checked by anything: the gate built only `loke`, so cli,
  # mcp-broker and mcp-toke could regress to any depth without failing a run. That is the state
  # every other tree was in before it was onboarded, and it is how 247 files came to have never
  # been compiled once.
  #
  # `moke` is deliberately NOT here. It has 0 compile errors and 252 of 252 interfaces but six
  # objects still fail IR assembly (MK21.16: T-35 truncation in four data modules, T-37 in
  # compute and ml/engine), so adding it would fail every gate run on a known, filed condition —
  # which trains people to ignore the gate. It joins when it links.
  if [[ -x ./scripts/build_trees.sh ]]; then
    ./scripts/build_trees.sh loke-cli || return 1
    # MK21.16: moke links as of 2026-09-24. Its demo datasets moved out of source literals
    # (T-35) and its @f64 accumulators were restructured (T-37), so it joins here as the
    # comment above said it would.
    ./scripts/build_trees.sh moke || return 1
  fi
  # F10.9: tkc.toml grants what its comments say (env_write refused, four classes granted),
  # measured with a probe, and all three entry modules just built bake that grant set.
  if [[ -x ./scripts/check_capabilities.sh ]]; then
    ./scripts/check_capabilities.sh || return 1
  fi
  # X8.9: the smoke servers run build/loke-smoke, whose keychain module selects a throwaway
  # keychain; nothing in the production binary can.
  if [[ -x ./scripts/check_smoke_keychain.sh ]]; then
    ./scripts/check_smoke_keychain.sh || return 1
  fi
}

step_test() {
  [[ -x ./scripts/run_tests.sh ]] || { echo "scripts/run_tests.sh missing or not executable" >&2; return 1; }
  ./scripts/run_tests.sh . || return 1
  # X8.10: the keychain guard still fails a test binary that imports the keychain and writes to
  # the watched file, and exempts, with a printed line, one that imports none. Against a
  # throwaway keychain, never the login one.
  if [[ -x ./scripts/check_keychain_guard.sh ]]; then
    ./scripts/check_keychain_guard.sh || return 1
  fi
  # F10.36: one real HTTP request per route. Handler tests never enter ooke's accept
  # loop, and that is where a server that crashed on every API request was hiding.
  if [[ -x ./scripts/smoke_serve.sh ]]; then
    ./scripts/smoke_serve.sh || return 1
  fi
  if [[ -x ./scripts/smoke_serve_moke.sh ]]; then
    ./scripts/smoke_serve_moke.sh || return 1
  fi
  # VM1.6: the built `loke benchmark` against a stand-in Ollama, judged on the result file it
  # writes. A couple of seconds; the stand-in takes a port from the OS, so no lock is needed.
  if [[ -x ./scripts/smoke_benchmark.sh ]]; then
    ./scripts/smoke_benchmark.sh || return 1
  fi
  # VM1.6e: the built `loke doctor` against a recording stand-in, judged on its report AND on
  # the requests that arrived. About a second; OS-assigned port, no lock.
  if [[ -x ./scripts/smoke_doctor.sh ]]; then
    ./scripts/smoke_doctor.sh || return 1
  fi
  # F8.4: the built `loke companion exo status` against a recording stand-in for Exo, judged
  # on its report, its exit status and the requests that arrived (GETs only). OS-assigned
  # ports, no lock.
  if [[ -x ./scripts/smoke_exo_status.sh ]]; then
    ./scripts/smoke_exo_status.sh || return 1
  fi
  # F3b.9: the built `loke privacy evaluate` against a recording stand-in for NER and
  # Presidio, judged on its report (per-layer spans, no value echoed, unavailable layers
  # named as such) and on the requests that arrived. OS-assigned port, no lock.
  if [[ -x ./scripts/smoke_privacy_evaluate.sh ]]; then
    ./scripts/smoke_privacy_evaluate.sh || return 1
  fi
  # GA5.31: the built `loke report` over a throwaway HOME whose loke.db is seeded with audit
  # rows, judged on the report body (one row per request, the right event types, no raw
  # value from memory_drawers). No port, no lock.
  if [[ -x ./scripts/smoke_report.sh ]]; then
    ./scripts/smoke_report.sh || return 1
  fi
  # The whole path: moke -> loke -> a recording fake model -> back. Asserts the model never
  # saw the PII and the user got it back. First ran end to end on 2026-09-25.
  if [[ -x ./scripts/smoke_e2e.sh ]]; then
    ./scripts/smoke_e2e.sh || return 1
  fi
  # F3.9: the privacy harness. Every built-in template x every regex detector type (plus NER
  # PERSON and a control) through the built loke's /api/pipeline, judged on what a recording
  # stand-in for Ollama received: no raw identifier, a typed placeholder, exact restoration.
  # Holds the fixed-port lock (it takes 11434). A few seconds.
  if [[ -x ./scripts/smoke_privacy_harness.sh ]]; then
    ./scripts/smoke_privacy_harness.sh || return 1
  fi
  # F3.9f: the built `loke proxy` against stalled, cut and oversized requests. About 45 seconds,
  # most of it waiting out the stalled clients.
  if [[ -x ./scripts/smoke_proxy_framing.sh ]]; then
    ./scripts/smoke_proxy_framing.sh || return 1
  fi
  # GA3: moke's chat page in headless Chrome against the whole stack. Skips, loudly, if
  # node or Chrome is missing.
  if [[ -x ./scripts/smoke_ui.sh ]]; then
    ./scripts/smoke_ui.sh || return 1
  fi
}

# --- Run -----------------------------------------------------------------

printf '\n%sloke quality gate%s\n\n' "$YELLOW" "$NC"

run_step toolchain "Toolchain"      step_toolchain
run_step checks    "Static checks"  step_checks
run_step build     "Build"          step_build
run_step test      "Tests"          step_test

if [[ "$RAN" -eq 0 ]]; then
  echo "no steps matched the given filters" >&2
  exit 2
fi

printf '%sGate passed%s\n\n' "$GREEN" "$NC"
