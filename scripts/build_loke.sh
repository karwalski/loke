#!/bin/sh
# build_loke.sh — Build the loke native binary.
#
# This is the `loke` target of the five build targets: packages/core/src,
# packages/shared/src, packages/browser/extensions and packages/browser/pages, linked
# into a single ooke-served binary on port 11430.
#
# The compile pipeline itself — fresh ooke .tki copy, dependency-ordered interface
# pass, compile census, undefined-symbol census, link — lives in
# scripts/lib/build_tree.sh, because four other trees need exactly the same pipeline
# with a different root list and a different (or absent) link phase. See
# scripts/build_trees.sh for the other four. What stays HERE is only what is specific
# to loke: the generated handler registry and the generated ooke server main.
#
# This script reports every compile failure and exits non-zero if any module failed.
# It does NOT suppress compiler stderr and does NOT pass
# -Wl,-undefined,dynamic_lookup, because both of those turn build failures into
# runtime crashes. A failure census is written to build/break-report.txt.

set -eu

PROJECTDIR="$(cd "$(dirname "$0")/.." && pwd)"
BROWSERDIR="$PROJECTDIR/packages/browser"
OOKE_DIR="${OOKE_DIR:-$HOME/tk/toke-ooke}"
TOKE_DIR="${TOKE_DIR:-$HOME/tk/toke}"

# Step 0: Toolchain guard — refuse to compile against an unverified toolchain
if [ -x "$PROJECTDIR/scripts/check_toolchain.sh" ]; then
  TOKE_DIR="$TOKE_DIR" OOKE_DIR="$OOKE_DIR" "$PROJECTDIR/scripts/check_toolchain.sh"
fi

# Step 1: Generate _serve_main.tk
# NOTE: match arms use $ok/$err and serverun's final parameter is [str] as of
# ooke 2.0.0. Keep this in sync with $OOKE_DIR/src/ooke.serve.tki.
#
# ooke 3.0.0-rc.2 (F10.39): $ookecfg is sixteen fields — serverhost is new, and rc.1's
# storebackend, logmaxlines and logmaxagedays are gone (logaccess, logerror, tlscert and
# tlskey replace them) — and serve.serverun takes the bind host after projectdir. The
# host comes from [server] host, which rc.2 defaults to 127.0.0.1; rc.1's serverun bound
# every interface (T-43/O-3). The fallback config below says 127.0.0.1 too.
cat > "$BROWSERDIR/_serve_main.tk" << 'MAIN'
(* Copyright 2026 loke contributors
   SPDX-License-Identifier: Apache-2.0 *)

m=app.main;
i=http:std.http;
i=log:std.log;
i=str:std.str;
i=path:std.path;
i=args:std.args;
i=config:ooke.config;
i=serve:ooke.serve;
i=handlers:ooke.handlers;

(* ooke.config exports configload and nothing else: cfgdefault is named in ooke's own
   cli.tkc.md as BLOCKED on a toke codegen bug and is not in ooke.config.tki. Calling
   it produced an undefined `_ooke_config_cfgdefault` at link time, which is the only
   place it was reported. The fallback config is built here instead, from the field
   list in ooke.config.tki. loke's own server port is 11430. *)
f=lokedefaultcfg():$ookecfg{
  <$ookecfg{
    sitename:"loke";
    siteurl:"http://127.0.0.1:11430";
    sitelanguage:"en-AU";
    buildoutput:"build";
    buildminify:false;
    buildinlinecss:false;
    serverport:11430;
    serverhost:"127.0.0.1";
    serverworkers:4;
    servercorsorigins:"";
    logaccess:"-";
    logerror:"";
    logaccessformat:"combined";
    tlscert:"";
    tlskey:"";
    apiprefix:"/api"
  }
};

f=main():i64{
  let projectdir=mt args.get(1 as u64) {$ok:v v;$err:e "."};
  let cfg=mt config.configload(path.join(projectdir;"ooke.toml")) {$ok:v v;$err:e lokedefaultcfg()};
  (* GA2.5: loke is a local server. ooke rc.2 binds [server] host, and ooke.toml sets
     127.0.0.1; ooke announces a loopback bind and says nothing about any other, so a host
     that is not loopback is warned about here, once, at start. It is a warning and not a
     refusal because the address is the user's to choose. *)
  let host=cfg.serverhost;
  if(host=="127.0.0.1" || host=="localhost" || host=="::1"){}el{
    (log.warn(str.concat("[server] host is not loopback: loke will accept connections from other machines on ";host);@()))
  };
  let handledpaths=handlers.registerall();
  (log.info(str.concat("registered ";str.concat(str.fromint(handledpaths.len);" handler routes"));@()));
  let r=mt serve.serverun(projectdir;cfg.serverhost;cfg.serverport;cfg.serverworkers;cfg.buildoutput;"";"";cfg.sitename;cfg.siteurl;cfg.sitelanguage;cfg.apiprefix;cfg.servercorsorigins;handledpaths) {$ok:v 0;$err:e 1};
  <r
};
MAIN

# Step 1b (X8.9): the SMOKE build's keychain module, build/smoke/keychain.tk.
#
# The smoke servers (smoke_serve, smoke_e2e, smoke_ui, smoke_privacy_harness and the tests that
# serve the built binary through scripts/lib/serve_built_loke.sh) run loke under a throwaway
# HOME, and a throwaway HOME does not isolate the keychain (X8.7): GET /api/settings reads, and
# a settings save writes, the user's default keychain. The user's decision (2026-12-22): the
# smoke servers select a throwaway keychain behind a TEST-ONLY BUILD, not an environment
# variable or config key the product reads (X8.3 removed those).
#
# So there is a second binary, packages/browser/build/loke-smoke: the same objects linked again
# with ONE module swapped, core.storage.keychain, for the version generated here. It is the
# production module with a guard at the top of each of its four keychain entry points (setkey,
# getkey, deletekey, haskey): smokeselect() creates $HOME/loke-smoke.keychain-db if it is not
# there and selects it with std.keychain.use, and if that fails the call fails (false, or "")
# without touching any keychain. It never falls back to the default keychain.
#
# Why per call and not once at start-up, in main: loke's server pre-forks its workers, and
# Security.framework is not usable in a child forked from a parent that has called it. A
# std.keychain.use in main, before the fork, made every worker abort (SIGABRT in
# SecKeychainGetUserInteractionAllowed, CoreAnalytics, measured 2026-12-22) at its first
# keychain call. The guard runs in the worker, so the parent never touches the keychain.
#
# The production binary links the module in packages/core/src/storage/keychain.tk, which calls
# neither keychain.use nor keychain.create, and nothing else in the product does:
# scripts/check_smoke_keychain.sh checks the sources and every production object on each gate run.
SMOKEDIR="$PROJECTDIR/build/smoke"
mkdir -p "$SMOKEDIR"
awk '
  /^i=kc:std\.keychain;$/ { print; print "i=os:std.os;"; print "i=file:std.file;"; next }
  /^f=setkey\(/ || /^f=deletekey\(/ || /^f=haskey\(/ { print; print "  if(!smokeselect()){ <false }el{};"; next }
  /^f=getkey\(/ { print; print "  if(!smokeselect()){ <\"\" }el{};"; next }
  { print }
  END {
    print ""
    print "(* X8.9: THE SMOKE BUILD ONLY. Generated by scripts/build_loke.sh (step 1b) from"
    print "   packages/core/src/storage/keychain.tk and linked into packages/browser/build/loke-smoke in"
    print "   place of it, never into loke. Every keychain call above goes to a throwaway keychain under"
    print "   the throwaway HOME, selected in the calling process; if it cannot be, the call fails. *)"
    print "f=smokeselect():bool{"
    print "  let p=str.concat(os.getenv(\"HOME\");\"/loke-smoke.keychain-db\");"
    print "  let made=mut.false;"
    print "  if(!file.exists(p)){ made=kc.create(p;\"loke-smoke\") }el{};"
    print "  <kc.use(p)"
    print "};"
  }
' "$PROJECTDIR/packages/core/src/storage/keychain.tk" > "$SMOKEDIR/keychain.tk"
grep -q '^f=smokeselect' "$SMOKEDIR/keychain.tk" && [ "$(grep -c 'if(!smokeselect())' "$SMOKEDIR/keychain.tk")" -eq 4 ] \
  || { echo "ERROR: build/smoke/keychain.tk did not get its four guards; core.storage.keychain changed shape (X8.9)" >&2; exit 1; }

# Step 2: the tree build.
#
# The interface dir and the object dir are pinned to the paths they have always had:
# scripts/run_tests.sh reads build/interfaces for -I and archives
# packages/browser/build/ooke into libloke.a, so moving either would break the test
# suite silently. The other four targets write under build/trees/<name>/ instead,
# which is also why the link line names its object dirs explicitly now — the old
# single `find build -name '*.o'` sweep would have put another target's objects on
# loke's link line and duplicated every symbol in core.
#
# --legacy-report keeps build/break-report.txt where CI uploads it from and where
# scripts/build_census.py looks when no --tree is given.
exec "$PROJECTDIR/scripts/lib/build_tree.sh" \
  --link=binary \
  --main="$BROWSERDIR/_serve_main.tk" \
  --binary="$BROWSERDIR/build/loke" \
  --smoke-swap="$SMOKEDIR/keychain.tk" \
  --smoke-binary="$BROWSERDIR/build/loke-smoke" \
  --iface="$PROJECTDIR/build/interfaces" \
  --objdir="$BROWSERDIR/build/ooke" \
  --report="$PROJECTDIR/build/trees/loke/break-report.txt" \
  --legacy-report="$PROJECTDIR/build/break-report.txt" \
  --gen-handlers="$BROWSERDIR/pages:$BROWSERDIR/_handlers.tk" \
  --extra="$BROWSERDIR/_handlers.tk:handlers" \
  --handler-iface-pass="$BROWSERDIR/pages" \
  --ooke-objs \
  loke \
  "$PROJECTDIR/packages/core/src" \
  "$PROJECTDIR/packages/shared/src" \
  "$BROWSERDIR/extensions" \
  "$BROWSERDIR/pages"
