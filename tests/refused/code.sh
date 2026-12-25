#!/bin/bash
# Applies each patch of `code/PACKAGE/` to a copy of that package, and passes only if the proved build refuses it with
# every text that the patch names behind `Refused:`. The copy as it is has to build, or a refusal would say nothing.
# RATTLE_BUILD is the command that builds a label, and MODULE goes before the label if another workspace builds it.
# The copies stay in `tests/refused/work`, which git ignores.
set -euo pipefail
cd "$(dirname "$0")/../.."

build=${RATTLE_BUILD:-bazel build --noshow_progress}
work=tests/refused/work
mkdir -p "$work"
log=$work/log

# A patch only changes files, so copying over them undoes it.
copy() { mkdir -p "$work/$1" && cp -r "$1/." "$work/$1"; }

builds() { $build "${MODULE:-}//$work/$1:$1" > "$log" 2>&1; }

failed=0
count=0
for folder in tests/refused/code/*/; do
  package=$(basename "$folder")
  copy "$package"
  builds "$package" || { cat "$log" >&2; echo "$package doesn't build without a patch" >&2; exit 1; }

  for patch in "$folder"*.patch; do
    count=$((count + 1))
    copy "$package"
    patch --quiet --no-backup-if-mismatch -d "$work/$package" -p1 < "$patch"
    if builds "$package"; then
      echo "accepted: $patch" >&2
      failed=1
      continue
    fi
    while read -r text; do
      grep -qF -- "$text" "$log" || { cat "$log" >&2; echo "$patch: refused, but not with: $text" >&2; failed=1; }
    done < <(sed -n 's/^Refused: //p' "$patch")
  done
  copy "$package"
done
[ "$failed" = 0 ] && echo "all $count patches are refused where they say"
exit "$failed"
