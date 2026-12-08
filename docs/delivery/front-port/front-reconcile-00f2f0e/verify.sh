#!/usr/bin/env bash
# Replays the remaining Front work onto 00f2f0e (or onto a later commit of the review lineage)
# and checks it. Changes no branch in the clone: it uses a temporary ref and a temporary worktree.
#
#   ./verify.sh /path/to/clone              checks the bundle and the patch series on 00f2f0e
#   ./verify.sh /path/to/clone <commit>     also replays the patches onto <commit>, after checking
#                                           that every file the series changes still has its
#                                           00f2f0e pre-image there
set -euo pipefail
REPO="${1:?path to a clone that contains 00f2f0e00aae9228bfaae2d019d359a379e2891a}"
TARGET="${2:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE=00f2f0e00aae9228bfaae2d019d359a379e2891a
BASE_TREE=98ddafe9368ae7d8544bc801fd906cd26c59867e
HEAD_EXPECTED=eae511046a83186aa3c314df85e768d9bacfa416
TREE_EXPECTED=222044dee8680ffe4f3712b70cb956cec634da51
COUNT=14

(cd "$HERE" && sha256sum -c SHA256SUMS --quiet) && echo "checksums: OK"
[ "$(git -C "$REPO" rev-parse "$BASE^{tree}")" = "$BASE_TREE" ] && echo "base 00f2f0e and its tree: OK"
git -C "$REPO" bundle verify "$HERE"/gravitre-front-*.bundle >/dev/null && echo "bundle prerequisite: OK"

# 1. The bundle.
git -C "$REPO" fetch -q "$HERE"/gravitre-front-*.bundle "front/reconcile-00f2f0e:refs/front-delivery/reconcile"
[ "$(git -C "$REPO" rev-parse refs/front-delivery/reconcile)" = "$HEAD_EXPECTED" ] && echo "bundle head: OK"
[ "$(git -C "$REPO" rev-parse 'refs/front-delivery/reconcile^{tree}')" = "$TREE_EXPECTED" ] && echo "bundle tree: OK"
git -C "$REPO" rev-list --reverse "$BASE..refs/front-delivery/reconcile" | cmp - <(cut -d' ' -f1 "$HERE/ordered-commits.txt") && echo "commit order ($COUNT): OK"
[ -z "$(git -C "$REPO" diff --name-only "$BASE" refs/front-delivery/reconcile | grep -v -E '^apps/(web|desktop)/')" ] && echo "only apps/web and apps/desktop change: OK"

check_images() { # $1 worktree, $2 column (1 = pre, 2 = post)
  local wt="$1" col="$2" n=0
  while read -r pre post path; do
    [ "$pre" = "#" ] && continue
    local want; if [ "$col" = 1 ]; then want="$pre"; else want="$post"; fi
    if [ "$want" = "-" ]; then [ ! -e "$wt/$path" ] || { echo "unexpected file: $path"; return 1; }
    else echo "$want  $wt/$path" | sha256sum -c --quiet || return 1; fi
    n=$((n+1))
  done < "$HERE/files.sha256"
  echo "$n"
}

# 2. The patch series on 00f2f0e, with pre- and post-images.
WT="$(mktemp -d)/front-am"
git -C "$REPO" worktree add -q --detach "$WT" "$BASE"
echo "pre-images at 00f2f0e: $(check_images "$WT" 1) OK"
git -C "$WT" -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
[ "$(git -C "$WT" rev-parse 'HEAD^{tree}')" = "$TREE_EXPECTED" ] && echo "patch series tree: OK"
echo "post-images: $(check_images "$WT" 2) OK"
git -C "$REPO" worktree remove --force "$WT"

# 3. Optional: a later commit of the review lineage.
if [ -n "$TARGET" ]; then
  WT2="$(mktemp -d)/front-target"
  git -C "$REPO" worktree add -q --detach "$WT2" "$TARGET"
  echo "pre-images at $TARGET: $(check_images "$WT2" 1) OK"
  git -C "$WT2" -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
  echo "post-images on $TARGET: $(check_images "$WT2" 2) OK"
  echo "replayed tree on $TARGET: $(git -C "$WT2" rev-parse 'HEAD^{tree}')"
  git -C "$REPO" worktree remove --force "$WT2"
fi
echo "Replay verified. Integrate with: git -C $REPO merge refs/front-delivery/reconcile (or git am patches/*.patch)."
