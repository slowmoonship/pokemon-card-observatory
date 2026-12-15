#!/bin/bash
set -eu
umask 077
cd "$(dirname "$0")/.."
exec timeout -k 15 1800 python3 -B scripts/bw_operate.py "$@"
