#!/usr/bin/env bash
# Checks the Front delivery from 1432900c1.
#   ./verify.sh /path/to/clone-containing-1432900c1
# Uses a temporary ref and a temporary worktree; changes no branch.
set -euo pipefail
REPO="${1:?path to a clone that contains 1432900c19fb314f96f75859db007981bc853b4e}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE=1432900c19fb314f96f75859db007981bc853b4e
BASE_TREE=cecaf02038372d7e5f3149570464ca1f262bea17
HEAD_EXPECTED=90350498ca67ddfd44004f1da50c04bdbc461b93
TREE_EXPECTED=c6eb563a5d67de3c63e765a9ba46d6f77393537b
REF=refs/front-delivery/front-s-9035049

(cd "$HERE" && sha256sum -c SHA256SUMS --quiet) && echo "checksums: OK"
[ "$(git -C "$REPO" rev-parse "$BASE^{tree}")" = "$BASE_TREE" ] && echo "base 1432900c1 and its tree: OK"
git -C "$REPO" bundle verify "$HERE"/gravitre-front-*.bundle >/dev/null && echo "bundle prerequisite: OK"
git -C "$REPO" -c fetch.fsckObjects=true fetch -q "$HERE"/gravitre-front-*.bundle "front/s-9035049:$REF"
[ "$(git -C "$REPO" rev-parse "$REF")" = "$HEAD_EXPECTED" ] && echo "bundle head: OK"
[ "$(git -C "$REPO" rev-parse "$REF^{tree}")" = "$TREE_EXPECTED" ] && echo "bundle tree: OK"
[ "$(git -C "$REPO" rev-list --count "$BASE..$REF")" = 4 ] && echo "4 commit(s): OK"
diff <(git -C "$REPO" rev-list --reverse "$BASE..$REF") "$HERE/ordered-commits.txt" && echo "commit order: OK"
[ -z "$(git -C "$REPO" diff --name-only "$BASE" "$REF" | grep -vE '^(apps/web/|apps/desktop/|e2e/front-journey/|docs/delivery/FRONT_002_CAPABILITY_MAP.md)')" ] && echo "only Front paths change: OK"
WT="$(mktemp -d)/front-s-9035049"
git -C "$REPO" -c core.hooksPath=/dev/null worktree add -q --detach "$WT" "$BASE"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$pre" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$pre  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "pre-images: $n OK"
git -C "$WT" -c core.hooksPath=/dev/null -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
[ "$(git -C "$WT" rev-parse 'HEAD^{tree}')" = "$TREE_EXPECTED" ] && echo "patch tree: OK"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$post" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$post  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "post-images: $n OK"
git -C "$REPO" worktree remove --force "$WT"
echo "Delivery verified. Integrate with: git -C $REPO merge --ff-only $REF (or git am patches/*.patch)."
