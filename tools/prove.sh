#!/bin/bash
# Prove a clean source snapshot. No host output link or toolchain required.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# == 0 ]] || { echo "usage: tools/prove.sh" >&2; exit 2; }
exec docker run --rm -v "$PWD:/source:ro" ghcr.io/backendcat/rattle-prebuilt:3237c1496-warm \
  bash -euo pipefail -c '
    mkdir "$HOME/project"
    cd "$HOME/project"
    tar -C /source --exclude=./.git --exclude=./.cache --exclude=./.scratch \
      --exclude="./bazel-*" --exclude=./MODULE.bazel.lock -cf - . | tar -xf -
    mkdir .cache
    ln -s "$RATTLE_UPSTREAM" .cache/upstream
    if [[ -f tools/prove-parts.sh ]]; then
      bash tools/prove-parts.sh
    else
      bazel build --jobs=4 --local_resources=memory=12288 //...
    fi
  '
