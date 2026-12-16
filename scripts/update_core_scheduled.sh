#!/bin/bash
# Paseo Automations Script entry for the daily production five-pack update.
# The guard delegates to:
#   scripts/update_core.sh run --state-branch core-state --allow-production-switch
# Exit codes: 0 success/no-op, 20 already completed today, 3 lock conflict, 1 failed.
set -eu
umask 077
cd "$(dirname "$0")/.."
exec python3 -B scripts/multi_pack/update_schedule.py "${1:-run}"
