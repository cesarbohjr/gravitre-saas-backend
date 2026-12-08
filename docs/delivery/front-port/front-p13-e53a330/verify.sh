#!/usr/bin/env bash
# Checks the Front delivery from da64fcfb8.
#   ./verify.sh /path/to/clone-containing-da64fcfb8
# Uses a temporary ref and a temporary worktree; changes no branch.
set -euo pipefail
REPO="${1:?path to a clone that contains da64fcfb801d78d0882c2e4cfbb94e7a02485caa}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE=da64fcfb801d78d0882c2e4cfbb94e7a02485caa
BASE_TREE=c5f41c524bb2c7199eaa891ce6c9f14758e73775
HEAD_EXPECTED=e53a330a73f4d146b331014fd0744485735e4de2
TREE_EXPECTED=8224c60eb1b580a3efcfb74a6b8653715fef0300
REF=refs/front-delivery/p13-e53a330

(cd "$HERE" && sha256sum -c SHA256SUMS --quiet) && echo "checksums: OK"
[ "$(git -C "$REPO" rev-parse "$BASE^{tree}")" = "$BASE_TREE" ] && echo "base da64fcfb8 and its tree: OK"
git -C "$REPO" bundle verify "$HERE"/gravitre-front-*.bundle >/dev/null && echo "bundle prerequisite: OK"
git -C "$REPO" -c fetch.fsckObjects=true fetch -q "$HERE"/gravitre-front-*.bundle "front/p13-e53a330:$REF"
[ "$(git -C "$REPO" rev-parse "$REF")" = "$HEAD_EXPECTED" ] && echo "bundle head: OK"
[ "$(git -C "$REPO" rev-parse "$REF^{tree}")" = "$TREE_EXPECTED" ] && echo "bundle tree: OK"
[ "$(git -C "$REPO" rev-list --count "$BASE..$REF")" = 1 ] && echo "one commit: OK"
diff <(git -C "$REPO" rev-list --reverse "$BASE..$REF") "$HERE/ordered-commits.txt" && echo "commit order: OK"
[ -z "$(git -C "$REPO" diff --name-only "$BASE" "$REF" | grep -vE '^(apps/web/|apps/desktop/|e2e/front-journey/)')" ] && echo "only Front paths change: OK"
WT="$(mktemp -d)/front-p13"
git -C "$REPO" -c core.hooksPath=/dev/null worktree add -q --detach "$WT" "$BASE"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$pre" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$pre  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "pre-images: $n OK"
git -C "$WT" -c core.hooksPath=/dev/null -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
[ "$(git -C "$WT" rev-parse 'HEAD^{tree}')" = "$TREE_EXPECTED" ] && echo "patch tree: OK"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$post" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$post  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "post-images: $n OK"
git -C "$REPO" worktree remove --force "$WT"
echo "Delivery verified. Integrate with: git -C $REPO merge --ff-only $REF (or git am patches/*.patch)."
