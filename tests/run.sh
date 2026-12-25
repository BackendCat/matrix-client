#!/bin/bash
# Starts the test server, runs the scenarios against a program, and stops the server.
# Usage: tests/run.sh PROGRAM [SCENARIO...]
# Needs docker, openssl and a Python with matrix-nio[e2e]: $PYTHON, or else `python3`. The program must not be replaced meanwhile.
set -euo pipefail

cd "$(dirname "$0")/.."
tests/server.sh start
trap 'tests/server.sh stop' EXIT
"${PYTHON:-python3}" tests/scenarios.py "$@"
