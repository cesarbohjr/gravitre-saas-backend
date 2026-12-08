#!/usr/bin/env bash
# Checks the Front delivery from 945479cf2.
#   ./verify.sh /path/to/clone-containing-945479cf2
# Uses a temporary ref and a temporary worktree; changes no branch.
set -euo pipefail
REPO="${1:?path to a clone that contains 945479cf22d142511db412d90f43d8da2b477667}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE=945479cf22d142511db412d90f43d8da2b477667
BASE_TREE=0b495eb01904c894350af3851b3ae399e41e3a5e
HEAD_EXPECTED=97c0ef8111b8e5ed9eaecdd865d50303901c257a
TREE_EXPECTED=a0f5e79c4b52f723fd486f3512e57f8ad8593249
REF=refs/front-delivery/p6-97c0ef8

(cd "$HERE" && sha256sum -c SHA256SUMS --quiet) && echo "checksums: OK"
[ "$(git -C "$REPO" rev-parse "$BASE^{tree}")" = "$BASE_TREE" ] && echo "base 945479cf2 and its tree: OK"
git -C "$REPO" bundle verify "$HERE"/gravitre-front-*.bundle >/dev/null && echo "bundle prerequisite: OK"
git -C "$REPO" -c fetch.fsckObjects=true fetch -q "$HERE"/gravitre-front-*.bundle "front/p6-97c0ef8:$REF"
[ "$(git -C "$REPO" rev-parse "$REF")" = "$HEAD_EXPECTED" ] && echo "bundle head: OK"
[ "$(git -C "$REPO" rev-parse "$REF^{tree}")" = "$TREE_EXPECTED" ] && echo "bundle tree: OK"
[ "$(git -C "$REPO" rev-list --count "$BASE..$REF")" = 2 ] && echo "two commits: OK"
diff <(git -C "$REPO" rev-list --reverse "$BASE..$REF") "$HERE/ordered-commits.txt" && echo "commit order: OK"
[ -z "$(git -C "$REPO" diff --name-only "$BASE" "$REF" | grep -vE '^(apps/web/|apps/desktop/|e2e/front-journey/)')" ] && echo "only Front paths change: OK"
WT="$(mktemp -d)/front-p4"
git -C "$REPO" -c core.hooksPath=/dev/null worktree add -q --detach "$WT" "$BASE"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$pre" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$pre  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "pre-images: $n OK"
git -C "$WT" -c core.hooksPath=/dev/null -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
[ "$(git -C "$WT" rev-parse 'HEAD^{tree}')" = "$TREE_EXPECTED" ] && echo "patch tree: OK"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$post" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$post  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "post-images: $n OK"
git -C "$REPO" worktree remove --force "$WT"
echo "Delivery verified. Integrate with: git -C $REPO merge --ff-only $REF (or git am patches/*.patch)."
