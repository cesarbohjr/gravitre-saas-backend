#!/usr/bin/env bash
# Checks the Front delivery from 87c114025.
#   ./verify.sh /path/to/clone-containing-87c114025
# Uses a temporary ref and a temporary worktree; changes no branch.
set -euo pipefail
REPO="${1:?path to a clone that contains 87c1140251fb381e033c586e37f150981eed7a5a}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE=87c1140251fb381e033c586e37f150981eed7a5a
BASE_TREE=c97436a4f371ca94b7c6a3bcb137be5c6eb23940
HEAD_EXPECTED=269103a30bf950546dafed998c53c45d6b88a0fe
TREE_EXPECTED=c90843f47c663a7f914ba4cb9d0d7d4de965a859
REF=refs/front-delivery/front-m1-same-run-269103a

(cd "$HERE" && sha256sum -c SHA256SUMS --quiet) && echo "checksums: OK"
[ "$(git -C "$REPO" rev-parse "$BASE^{tree}")" = "$BASE_TREE" ] && echo "base 87c114025 and its tree: OK"
git -C "$REPO" bundle verify "$HERE"/gravitre-front-*.bundle >/dev/null && echo "bundle prerequisite: OK"
git -C "$REPO" -c fetch.fsckObjects=true fetch -q "$HERE"/gravitre-front-*.bundle "front/m1-same-run-269103a:$REF"
[ "$(git -C "$REPO" rev-parse "$REF")" = "$HEAD_EXPECTED" ] && echo "bundle head: OK"
[ "$(git -C "$REPO" rev-parse "$REF^{tree}")" = "$TREE_EXPECTED" ] && echo "bundle tree: OK"
[ "$(git -C "$REPO" rev-list --count "$BASE..$REF")" = 1 ] && echo "1 commit(s): OK"
diff <(git -C "$REPO" rev-list --reverse "$BASE..$REF") "$HERE/ordered-commits.txt" && echo "commit order: OK"
[ -z "$(git -C "$REPO" diff --name-only "$BASE" "$REF" | grep -vE '^(apps/web/|apps/desktop/|apps/mobile/|e2e/front-journey/)')" ] && echo "only Front paths change: OK"
WT="$(mktemp -d)/front-m1-same-run-269103a"
git -C "$REPO" -c core.hooksPath=/dev/null worktree add -q --detach "$WT" "$BASE"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$pre" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$pre  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "pre-images: $n OK"
git -C "$WT" -c core.hooksPath=/dev/null -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
[ "$(git -C "$WT" rev-parse 'HEAD^{tree}')" = "$TREE_EXPECTED" ] && echo "patch tree: OK"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$post" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$post  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "post-images: $n OK"
git -C "$REPO" worktree remove --force "$WT"
echo "Delivery verified. Integrate with: git -C $REPO merge --ff-only $REF (or git am patches/*.patch)."
