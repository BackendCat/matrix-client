#!/bin/bash
# Prints the licences of all code by others that the built program contains.
# Usage: tools/licenses.sh RATCHET PASSHASH, where these are the folders of the two libraries.
# Rattle's library is linked into each program. Not every part of it is in this one, but all its licences are given, since
# that is simpler to keep true than a choice.
set -euo pipefail

cd "$(dirname "$0")/.."
upstream=.cache/upstream

echo "The program is under the MIT license, in the file LICENSE beside this one."
echo "It contains code by others, under the licenses below."

# The same text often lies in several folders.
declare -A printed
print() {
  hash=$(sha256sum < "$2")
  printf '\n%s\n%s\n\n' "$(printf '=%.0s' {1..80})" "$1"
  if [[ -n ${printed[$hash]:-} ]]; then
    echo "The same text as for ${printed[$hash]}."
    return
  fi
  printed[$hash]=$1
  cat "$2"
}
# Every licence and notice below the folder $2, under the name $1.
print_all() {
  while IFS= read -r -d '' file; do
    print "$1: ${file#"$2/"}" "$file"
  done < <(find -L "$2" \( -name .cache -o -name .scratch -o -name 'bazel-*' -o -name tests \) -prune -o -type f \
    \( -iname 'license*' -o -iname 'notice*' -o -iname 'copying*' -o -path '*/licenses/*' \) -print0 | LC_ALL=C sort -z)
}
print_all "coilson, https://github.com/iluebbe/coilson" third_party/coilson
print_all "curdle, https://github.com/oddurs/curdle" third_party/curdle
print_all "ratchet, https://github.com/BackendCat/ratchet" "$1"
print_all "passhash, https://github.com/BackendCat/passhash" "$2"
print "Rattle, https://github.com/anthropics/rattle" $upstream/LICENSE
print "Rattle: NOTICE" $upstream/NOTICE
print "Rattle: rattle/NOTICE" $upstream/rattle/NOTICE
while IFS= read -r -d '' file; do
  print "Rattle: ${file#"$upstream/"}" "$file"
done < <(find $upstream/rattle/library $upstream/rattle/third_party/{bumpalo,crossbeam,fdlibm,flume,rustix} -type f -path '*/third_party/*' ! -name '*.rt' \
  \( -iname '*license' -o -iname 'license*' -o -iname 'copying*' -o -iname 'copyright*' -o -iname 'notice*' \) -print0 | LC_ALL=C sort -z)
