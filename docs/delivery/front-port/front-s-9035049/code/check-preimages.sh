#!/usr/bin/env bash
# Compares a checkout you already have with this package's pre-images, file by file.
#   ./check-preimages.sh /path/to/checkout
# Reads only; needs neither the base commit nor git. Use it when verify.sh stops at the base tree.
set -uo pipefail
DIR="${1:?path to a checkout}"
HERE="$(cd "$(dirname "$0")" && pwd)"
same=0; differ=0
while read -r pre post path; do [ "$pre" = "#" ] && continue
  f="$DIR/$path"
  if [ "$pre" = "-" ]; then
    if [ -e "$f" ]; then echo "DIFFERS  $path (absent at the base, present here)"; differ=$((differ+1)); else echo "same     $path (absent)"; same=$((same+1)); fi
  elif [ ! -e "$f" ]; then echo "DIFFERS  $path (missing here)"; differ=$((differ+1))
  elif [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$pre" ]; then echo "same     $path"; same=$((same+1))
  elif [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$post" ]; then echo "APPLIED  $path (already matches the post-image)"; differ=$((differ+1))
  else echo "DIFFERS  $path"; differ=$((differ+1)); fi
done < "$HERE/files.sha256"
echo "$same same, $differ differ"
[ "$differ" = 0 ]
