#!/bin/bash
# Browser regression runner with a hard process-level backstop.
#
# Usage: tests/browser.sh <public|local> <port> [faces-dir]
#
# The Playwright suites already bound every operation internally; this
# wrapper adds `timeout --signal=KILL` as a last resort so a wedged browser
# or Node process can never outlive the test run. Node is started in its own
# process group (setsid) and cleanup kills exactly that group, so browsers
# belonging to other projects on this machine are never touched.
set -eu
umask 077
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
EVIDENCE="${EVIDENCE_ROOT:-$ROOT/../binance-v1-evidence/round5}"
MODE="${1:?public|local}"
PORT="${2:?preview port}"
HARD_LIMIT="${BROWSER_HARD_LIMIT:-900}"

export LOCAL_RESEARCH=false
if test "$MODE" = local; then export LOCAL_RESEARCH=true; fi
export SCREENSHOT_DIR="$EVIDENCE/screenshots/$MODE"
export PREVIEW_URL="http://127.0.0.1:$PORT"
mkdir -p "$SCREENSHOT_DIR"

run_suite() {
  # Start the suite in a dedicated process group so the backstop can reap
  # the suite's own browser children and nothing else.
  local log="$1"; shift
  setsid timeout --signal=KILL --kill-after=10 "$HARD_LIMIT" node "$@" > "$log" 2>&1 &
  local pid=$!
  local status=0
  wait "$pid" || status=$?
  if test $status -ne 0; then
    # Ensure no member of this suite's process group survives.
    kill -KILL -- -"$pid" 2>/dev/null || true
  fi
  cat "$log"
  return $status
}

status=0
run_suite "$EVIDENCE/browser-$MODE.log" "$ROOT/tests/browser_binance.cjs" || status=$?

if test "$MODE" = local && test $status -eq 0 && test -n "${3:-}"; then
  run_suite "$EVIDENCE/browser-faces.log" "$ROOT/tests/browser_bw_faces.cjs" "$3" || status=$?
  cat "$EVIDENCE/browser-faces.log" >> "$EVIDENCE/browser-$MODE.log"
fi
exit $status
