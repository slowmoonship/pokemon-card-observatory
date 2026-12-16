#!/bin/bash
# Deterministic five-pack observatory update entry (candidate state by default).
# Usage: scripts/update_core.sh run [--state-branch core-state-candidate] [--no-publish]
set -eu
umask 077
cd "$(dirname "$0")/.."
exec timeout -k 15 3600 python3 -B scripts/multi_pack/update_core.py "$@"
