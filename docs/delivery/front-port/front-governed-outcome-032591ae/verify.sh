#!/usr/bin/env bash
# Checks the Front governed-outcome delivery on the joined batch 032591ae.
#   ./verify.sh /path/to/clone-containing-032591ae
# Uses a temporary ref and a temporary worktree; changes no branch.
set -euo pipefail
REPO="${1:?path to a clone that contains 032591ae920196a77c26b2561c646636d051c00e}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE=032591ae920196a77c26b2561c646636d051c00e
BASE_TREE=568b7f5b2c99c5961e2e4b7a5ec5659a00624384
HEAD_EXPECTED=b829c13178730db70b928c758ed9e88e5e610dfa
TREE_EXPECTED=1933c0733e3b8f1e08dba3673175ee2789edf3ab
REF=refs/front-delivery/governed-outcome

(cd "$HERE" && sha256sum -c SHA256SUMS --quiet) && echo "checksums: OK"
[ "$(git -C "$REPO" rev-parse "$BASE^{tree}")" = "$BASE_TREE" ] && echo "base 032591ae and its tree: OK"
git -C "$REPO" bundle verify "$HERE"/gravitre-front-*.bundle >/dev/null && echo "bundle prerequisite: OK"
git -C "$REPO" fetch -q "$HERE"/gravitre-front-*.bundle "front/governed-outcome-032591ae:$REF"
[ "$(git -C "$REPO" rev-parse "$REF")" = "$HEAD_EXPECTED" ] && echo "bundle head: OK"
[ "$(git -C "$REPO" rev-parse "$REF^{tree}")" = "$TREE_EXPECTED" ] && echo "bundle tree: OK"
[ "$(git -C "$REPO" rev-list --count "$BASE..$REF")" = 7 ] && echo "seven commits: OK"
diff <(git -C "$REPO" rev-list --reverse "$BASE..$REF") "$HERE/ordered-commits.txt" && echo "commit order: OK"
[ -z "$(git -C "$REPO" diff --name-only "$BASE" "$REF" | grep -vE '^(apps/web/|apps/desktop/|e2e/front-journey/|playwright\.front-journey\.config\.ts$)')" ] && echo "only Front paths change: OK"
WT="$(mktemp -d)/front-governed"
git -C "$REPO" worktree add -q --detach "$WT" "$BASE"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$pre" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$pre  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "pre-images: $n OK"
git -C "$WT" -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
[ "$(git -C "$WT" rev-parse 'HEAD^{tree}')" = "$TREE_EXPECTED" ] && echo "patch tree: OK"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue; echo "$post  $WT/$path" | sha256sum -c --quiet; n=$((n+1)); done < "$HERE/files.sha256"; echo "post-images: $n OK"
git -C "$REPO" worktree remove --force "$WT"
echo "Delivery verified. Integrate with: git -C $REPO merge --ff-only $REF (or git am patches/*.patch)."
