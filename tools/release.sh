#!/bin/bash
# Makes the file of a release in `.scratch/release/`: an archive with the program, its wrapper, an example and all licences. Beside it lies
# its SHA-256. This publishes nothing.
# Usage: tools/release.sh VERSION [PROGRAM]
# PROGRAM is what a build with all proofs made. Without it, that build is done first. What `tools/unproved.sh` makes is not
# for a release, and this script can't tell the two apart. RATCHET and PASSHASH name the folders of these libraries, at the
# versions in MODULE.bazel.
set -euo pipefail

cd "$(dirname "$0")/.."
version=$1
if [[ -n $(git status --porcelain) ]]; then
  echo "there are changes without a commit, so nobody could make the same release" >&2
  exit 1
fi
if [[ $# -lt 2 ]]; then
  bazel build //programs/matrix
fi
program=${2:-bazel-bin/programs/matrix/matrix}
if [[ $(file -bL "$program") != *static* ]]; then
  echo "$program needs libraries of the system" >&2
  exit 1
fi

name=matrix-client-$version-linux-x86_64
out=.scratch/release
rm -rf "${out:?}/${name:?}"
mkdir -p "$out/$name"
install -m 755 "$program" "$out/$name/matrix"
install -m 755 programs/matrix/matrix.sh "$out/$name/"
install -m 644 examples/ping.py docs/bot.md "$out/$name/"
tools/licenses.sh "${RATCHET:-.cache/ratchet}" "${PASSHASH:-.cache/passhash}" > "$out/$name/LICENSES-OF-OTHERS.txt"
install -m 644 LICENSE "$out/$name/"

# The README names the archive's hash, so a commit of the README alone must not change the archive.
committed=$(git log -1 --format=%ct -- . ':!README.md')

cd $out
# Two runs give the same archive.
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$committed" -c "$name" | gzip -n9 > "$name.tar.gz"
rm -rf "${name:?}"
sha256sum "$name.tar.gz" | tee "$name.tar.gz.sha256"
