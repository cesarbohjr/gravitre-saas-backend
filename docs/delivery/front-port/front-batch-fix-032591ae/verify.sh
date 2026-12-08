#!/usr/bin/env bash
# Checks the Front correction on the joined batch 032591ae.
#   ./verify.sh /path/to/clone-containing-032591ae
# Uses a temporary ref and a temporary worktree; changes no branch.
set -euo pipefail
REPO="${1:?path to a clone that contains 032591ae920196a77c26b2561c646636d051c00e}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE=032591ae920196a77c26b2561c646636d051c00e
BASE_TREE=568b7f5b2c99c5961e2e4b7a5ec5659a00624384
HEAD_EXPECTED=95f9058333ac0711038be4449b1a7fd3866f8a32
TREE_EXPECTED=08bf149c2f724cd5d13211fb7c459b2cca7ca9ed

(cd "$HERE" && sha256sum -c SHA256SUMS --quiet) && echo "checksums: OK"
[ "$(git -C "$REPO" rev-parse "$BASE^{tree}")" = "$BASE_TREE" ] && echo "base 032591ae and its tree: OK"
git -C "$REPO" bundle verify "$HERE"/gravitre-front-*.bundle >/dev/null && echo "bundle prerequisite: OK"
git -C "$REPO" fetch -q "$HERE"/gravitre-front-*.bundle "front/batch-fix-032591ae:refs/front-delivery/batch-fix"
[ "$(git -C "$REPO" rev-parse refs/front-delivery/batch-fix)" = "$HEAD_EXPECTED" ] && echo "bundle head: OK"
[ "$(git -C "$REPO" rev-parse 'refs/front-delivery/batch-fix^{tree}')" = "$TREE_EXPECTED" ] && echo "bundle tree: OK"
[ "$(git -C "$REPO" rev-list --count "$BASE..refs/front-delivery/batch-fix")" = 1 ] && echo "one commit: OK"
[ -z "$(git -C "$REPO" diff --name-only "$BASE" refs/front-delivery/batch-fix | grep -v '^apps/web/')" ] && echo "only apps/web changes: OK"
WT="$(mktemp -d)/front-fix"
git -C "$REPO" worktree add -q --detach "$WT" "$BASE"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$pre" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$pre  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "pre-images: $n OK"
git -C "$WT" -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
[ "$(git -C "$WT" rev-parse 'HEAD^{tree}')" = "$TREE_EXPECTED" ] && echo "patch tree: OK"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue; echo "$post  $WT/$path" | sha256sum -c --quiet; n=$((n+1)); done < "$HERE/files.sha256"; echo "post-images: $n OK"
git -C "$REPO" worktree remove --force "$WT"
echo "Correction verified. Integrate with: git -C $REPO merge --ff-only refs/front-delivery/batch-fix (or git am patches/*.patch)."
