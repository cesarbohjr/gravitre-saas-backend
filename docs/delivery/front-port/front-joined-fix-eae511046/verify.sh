#!/usr/bin/env bash
# Checks the Front correction on the joined review source eae511046.
#   ./verify.sh /path/to/clone-containing-eae511046
# Uses a temporary ref and a temporary worktree; changes no branch.
set -euo pipefail
REPO="${1:?path to a clone that contains eae511046a83186aa3c314df85e768d9bacfa416}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE=eae511046a83186aa3c314df85e768d9bacfa416
BASE_TREE=222044dee8680ffe4f3712b70cb956cec634da51
HEAD_EXPECTED=7dc89272097a5ae03d3525c8db43d3cd44b6cf4d
TREE_EXPECTED=497afc5ac4f0f27ecb6fefe8d2c7221c51b6132a

(cd "$HERE" && sha256sum -c SHA256SUMS --quiet) && echo "checksums: OK"
[ "$(git -C "$REPO" rev-parse "$BASE^{tree}")" = "$BASE_TREE" ] && echo "base eae511046 and its tree: OK"
git -C "$REPO" bundle verify "$HERE"/gravitre-front-*.bundle >/dev/null && echo "bundle prerequisite: OK"
git -C "$REPO" fetch -q "$HERE"/gravitre-front-*.bundle "front/joined-fix-eae511046:refs/front-delivery/joined-fix"
[ "$(git -C "$REPO" rev-parse refs/front-delivery/joined-fix)" = "$HEAD_EXPECTED" ] && echo "bundle head: OK"
[ "$(git -C "$REPO" rev-parse 'refs/front-delivery/joined-fix^{tree}')" = "$TREE_EXPECTED" ] && echo "bundle tree: OK"
[ "$(git -C "$REPO" rev-list --count "$BASE..refs/front-delivery/joined-fix")" = 1 ] && echo "one commit: OK"
[ -z "$(git -C "$REPO" diff --name-only "$BASE" refs/front-delivery/joined-fix | grep -v '^apps/web/')" ] && echo "only apps/web changes: OK"
WT="$(mktemp -d)/front-fix"
git -C "$REPO" worktree add -q --detach "$WT" "$BASE"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$pre" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$pre  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "pre-images: $n OK"
git -C "$WT" -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
[ "$(git -C "$WT" rev-parse 'HEAD^{tree}')" = "$TREE_EXPECTED" ] && echo "patch tree: OK"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue; echo "$post  $WT/$path" | sha256sum -c --quiet; n=$((n+1)); done < "$HERE/files.sha256"; echo "post-images: $n OK"
git -C "$REPO" worktree remove --force "$WT"
echo "Correction verified. Integrate with: git -C $REPO merge --ff-only refs/front-delivery/joined-fix (or git am patches/*.patch)."
