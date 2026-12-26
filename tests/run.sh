#!/bin/bash
# Runs the scenarios against a program: first those with a made-up server and, if none is named, a minute of histories by chance and some of comings and goings and of whole lives, then those with a real one in a container.
# Usage: tests/run.sh PROGRAM [SCENARIO...]
# Needs docker, openssl and a Python with tests/requirements.txt: $PYTHON, or else `python3`. The program must not be replaced meanwhile.
set -euo pipefail

cd "$(dirname "$0")/.."
# In a release check, the example tested below must be the one we ship.
case "$1" in
  */matrix-client-*-linux-x86_64/matrix)
    cmp examples/ping.py "${1%/*}/ping.py"
    cmp docs/bot.md "${1%/*}/bot.md"
    ;;
esac
"${PYTHON:-python3}" tests/attacks.py "$@"
"${PYTHON:-python3}" tests/owners.py "$@"
[ $# -gt 1 ] || "${PYTHON:-python3}" tests/events.py "$1"
[ $# -gt 1 ] || "${PYTHON:-python3}" tests/ping.py "$1"
[ $# -gt 1 ] || "${PYTHON:-python3}" tests/ping_cuts.py "$1"
"${PYTHON:-python3}" tests/backups.py "$@"
"${PYTHON:-python3}" tests/letters.py "$@"
[ $# -gt 1 ] || "${PYTHON:-python3}" tests/histories.py "$1"
[ $# -gt 1 ] || "${PYTHON:-python3}" tests/comings.py "$1"
[ $# -gt 1 ] || "${PYTHON:-python3}" tests/lives.py "$1"
tests/server.sh start
trap 'tests/server.sh stop' EXIT
"${PYTHON:-python3}" tests/with_mautrix.py "$@"
"${PYTHON:-python3}" tests/scenarios.py "$@"
