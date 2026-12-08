#!/usr/bin/env bash
# Replays the Front delivery on a clone that contains 4ae2a4bb and checks it is byte-identical.
# Usage: ./verify.sh /path/to/gravitre-clone   (run from this folder; changes nothing in the clone's branches)
set -euo pipefail
REPO="${1:?path to a clone that contains 4ae2a4bb5251e008ec1c9f7adde7123740fea192}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE=4ae2a4bb5251e008ec1c9f7adde7123740fea192
HEAD_EXPECTED=8e63d8b3a6176cd5befced8a489bec64de4470bc
TREE_EXPECTED=894b543a8603b16dc158aecea674bb4dd1af4895

(cd "$HERE" && sha256sum -c SHA256SUMS --quiet) && echo "checksums: OK"
git -C "$REPO" cat-file -e "$BASE^{commit}"
git -C "$REPO" bundle verify "$HERE"/gravitre-front-*.bundle >/dev/null && echo "bundle prerequisites: OK"

# 1. The bundle.
git -C "$REPO" fetch -q "$HERE"/gravitre-front-*.bundle "front/gen2-port:refs/front-delivery/bundle"
[ "$(git -C "$REPO" rev-parse refs/front-delivery/bundle)" = "$HEAD_EXPECTED" ] && echo "bundle head: OK"
[ "$(git -C "$REPO" rev-parse 'refs/front-delivery/bundle^{tree}')" = "$TREE_EXPECTED" ] && echo "bundle tree: OK"

# 2. The patch series, on a throwaway worktree.
WT="$(mktemp -d)/front-am"
git -C "$REPO" worktree add -q --detach "$WT" "$BASE"
git -C "$WT" -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
[ "$(git -C "$WT" rev-parse 'HEAD^{tree}')" = "$TREE_EXPECTED" ] && echo "patch series tree: OK"

# 3. Every changed file's post-image.
while read -r pre post path; do
  [ "$pre" = "#" ] && continue
  if [ "$post" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$post  $WT/$path" | sha256sum -c --quiet; fi
done < "$HERE/files.sha256" && echo "per-file post-images: OK"
git -C "$REPO" worktree remove --force "$WT"
echo "Replay verified. Integrate with: git -C $REPO merge refs/front-delivery/bundle  (or cherry-pick the 12 commits)."
