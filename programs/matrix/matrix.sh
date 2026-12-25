#!/bin/sh
# Runs the program and hides what is typed meanwhile, which the program can't do itself. Only `login` and `verify` need it.
# MATRIX names the program, if it is not beside this script.

program=${MATRIX:-$(dirname "$0")/matrix}
if [ -t 0 ]; then
  settings=$(stty -g)
  trap 'stty "$settings"' EXIT
  trap 'exit 130' HUP INT TERM
  stty -echo
fi
"$program" "$@"
