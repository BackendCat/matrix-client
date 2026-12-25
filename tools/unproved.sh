#!/bin/bash
# Compiles a program and the packages that it uses without proofs, optimized, into `.scratch/unproved/`.
# That is for tests only: in a build without proofs, even safe code can corrupt memory. Nobody's keys should meet it.
# Usage: tools/unproved.sh FOLDER
# The compiler's checkout is `.cache/upstream`. Its built library is there too, or in the folder $RATTLE_LIBRARY.
set -euo pipefail

cd "$(dirname "$0")/.."
upstream=.cache/upstream/rattle
library=(core os access heap global alloc std)
hashing=.cache/passhash/hashing
ratchet=.cache/ratchet
# In the order in which they use each other.
crates=(
  $hashing/sha256 $hashing/kdf $ratchet/hashing/sha2_512 $ratchet/sealing/third_party/rattle-tls:fips197_aes $ratchet/sealing/aes_cbc
  $ratchet/curve/third_party/rattle-x25519/rfc7748 $ratchet/curve/third_party/rattle-x25519/x25519 $ratchet/curve/ed25519
  $ratchet/randomness $ratchet/matrix_encoding $ratchet/keys $ratchet/megolm $ratchet/olm
  third_party/coilson signed_json matrix_http matrix_client
)
out=.scratch/unproved
mkdir -p $out

interfaces=()
for crate in "${library[@]}"; do
  interfaces+=("$crate=${RATTLE_LIBRARY:-$upstream/bazel-bin/library}/$crate/$crate.rti")
done

folder=$1
program=$(basename "$folder")
source=$(ls "$folder"/src/main.r[st])
below=core,std
roots=()
for crate in "${crates[@]}"; do
  path=${crate%:*}
  [ -f "$path/src/lib.rt" ] || continue
  name=$(basename "${crate#*:}")
  roots+=("$name=$path/src/lib.rt,$below")
  below+=,$name
done

"${RATTLE_COMPILER:-$upstream/build/rattle}" build --unproved -O3 --whole-program --crate-name "$program" \
  --output "$out/$program" --library-crates "$(IFS=,; echo "${library[*]}")" "${interfaces[@]}" \
  "${roots[@]}" "$program=$source,$below"
