#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
gcc -O3 -shared -fPIC -o libkeccak.so keccak.c
gcc -O3 -shared -fPIC -o libsim.so sim.c
