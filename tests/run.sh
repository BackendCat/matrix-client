#!/bin/bash
# Runs the scenarios against a program: first those with a made-up server, then those with a real one in a container.
# Usage: tests/run.sh PROGRAM [SCENARIO...]
# Needs docker, openssl and a Python with tests/requirements.txt: $PYTHON, or else `python3`. The program must not be replaced meanwhile.
set -euo pipefail

cd "$(dirname "$0")/.."
"${PYTHON:-python3}" tests/attacks.py "$@"
"${PYTHON:-python3}" tests/owners.py "$@"
tests/server.sh start
trap 'tests/server.sh stop' EXIT
"${PYTHON:-python3}" tests/with_mautrix.py "$@"
"${PYTHON:-python3}" tests/scenarios.py "$@"
