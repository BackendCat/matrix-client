#!/bin/sh
# Runs the program. For `login`, `verify` and `restore` it hides what is typed meanwhile, which the program can't do itself.
# MATRIX names the program, if it is not beside this script.

program=${MATRIX:-$(dirname "$0")/matrix}
case $1 in login | verify | restore) is_secret=1 ;; *) is_secret= ;; esac
if [ -n "$is_secret" ]; then
  # A core dump would have the keys in it.
  ulimit -c 0
fi
if [ -n "$is_secret" ] && [ -t 0 ]; then
  settings=$(stty -g) || exit 1
  # If the call ends before it asks, the shell would take what was typed for a command, and keep it in its history.
  finish() {
    stty -icanon min 0 time 0 && cat > /dev/null
    stty "$settings"
  }
  trap finish EXIT
  trap 'exit 130' HUP INT TERM
  # A shell shows what is typed again while the program is stopped, and also after `fg`.
  trap '' TSTP QUIT
  stty -echo || exit 1
fi
"$program" "$@"
