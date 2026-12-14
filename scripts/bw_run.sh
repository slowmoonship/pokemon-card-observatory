#!/bin/bash
# Usage: bw_run.sh COMMAND [--budget N] [--logs N] [--repair N] [--receipts N]
# daily-update       capture complete UTC days
# history-repair     bounded historical update (zero all three queues for offline)
# release-candidate  offline rebuild, stage and audit private candidate
# status             show current pointer and daily cutoff
# audit              reconcile, freeze or reuse manifest, replay, inspect pending
# preview-public | preview-local   check or serve existing build in foreground
# Exit 2 usage, 3 locked, other nonzero pipeline errors. No publication.
set -eu
umask 077
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
E="${EVIDENCE_ROOT:-$ROOT/../binance-v1-evidence}"
R="$E/round5"
DB="${CATALOGUE_DB:-$ROOT/../../pokemon-card-observatory/data/processed/renaiss-r3/catalogue.sqlite}"
entry="${1:-}"
case "$entry" in
  daily-update|history-repair|release-candidate|status|audit|preview-public|preview-local) ;;
  --help|-h) sed -n '2,9p' "$0"; exit 0;;
  *) sed -n '2,9p' "$0" >&2; exit 2;;
esac
shift
budget=250 logs=10 repair=10 receipts=180
while (($#)); do
  [[ ${2:-} =~ ^[0-9]+$ ]] || exit 2
  case "$1" in
    --budget|--logs|--repair|--receipts) printf -v "${1#--}" '%s' "$2";;
    *) exit 2;;
  esac
  shift 2
done
case "$(realpath -m "$R")/" in "$ROOT/"*) echo "private root required" >&2; exit 2;; esac
mkdir -p "$R"
update=(python3 scripts/bw_update.py "$E/round3" "$R" "$DB")
audit_snapshot() {
  exec 8>>"$R/update.lock" 9>>"$R/daily/update.lock"
  flock -n 8 || exit 3
  flock -sn 9 || exit 3
  test -s "$R/candidate.json"
  python3 scripts/bw_report.py "$R"
  name=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$R/snapshots/current.json")
  manifest="$R/snapshots/$name.manifest.gz"
  args=("$R" "$R/snapshots/$name" "$manifest")
  if [[ ! -e $manifest ]]; then python3 scripts/bw_audit.py freeze "${args[@]}"; fi
  python3 scripts/bw_audit.py replay "${args[@]}"
  python3 scripts/bw_audit.py pending "${args[@]}"
}
log="$R/automation-$entry.log"
exec 3>&1 4>&2
finish() {
  rc=$?
  echo "=== $(date -u +%FT%TZ) $entry exit=$rc" >>"$log"
  tail -5 "$log" >&3
  if ((rc)); then echo "ALERT $entry exit=$rc see $log" >&4; fi
}
trap finish EXIT
{
  echo "=== $(date -u +%FT%TZ) $entry budget=$budget"
  case "$entry" in
    daily-update) "${update[@]}" --mode daily-refresh --budget "$budget";;
    history-repair) "${update[@]}" --logs "$logs" --repair "$repair" --receipts "$receipts" --budget "$budget";;
    release-candidate)
      "${update[@]}" --budget 0
      "${update[@]}" --mode stage --budget 0
      audit_snapshot;;
    audit) audit_snapshot;;
    status)
      cat "$R/snapshots/current.json"
      python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["days"][-1]["date"])' "$R/daily/complete.json";;
    preview-*)
      role=${entry#preview-}
      python3 scripts/bw_preview.py status "$role" "$R" ||
        python3 scripts/bw_preview.py start "$role" "$R";;
  esac
} >>"$log" 2>&1
