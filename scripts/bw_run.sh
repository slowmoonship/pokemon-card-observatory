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
exec python3 scripts/bw_supervise.py "$entry" "$E" "$DB" "$budget" "$logs" "$repair" "$receipts"
