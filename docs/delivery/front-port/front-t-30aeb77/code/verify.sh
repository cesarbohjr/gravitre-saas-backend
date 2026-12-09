#!/usr/bin/env bash
# Checks the Front delivery from 90350498c.
#   ./verify.sh /path/to/clone-containing-90350498c
# Uses a temporary ref and a temporary worktree; changes no branch.
set -euo pipefail
REPO="${1:?path to a clone that contains 90350498ca67ddfd44004f1da50c04bdbc461b93}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BASE=90350498ca67ddfd44004f1da50c04bdbc461b93
BASE_TREE=c6eb563a5d67de3c63e765a9ba46d6f77393537b
HEAD_EXPECTED=30aeb77c33ad164e682391e6348bb8008a8d333d
TREE_EXPECTED=9f28eb07b6bacf76cb0dcb8e6253abb6620e1859
REF=refs/front-delivery/front-t-30aeb77

(cd "$HERE" && sha256sum -c SHA256SUMS --quiet) && echo "checksums: OK"
[ "$(git -C "$REPO" rev-parse "$BASE^{tree}")" = "$BASE_TREE" ] && echo "base 90350498c and its tree: OK"
git -C "$REPO" bundle verify "$HERE"/gravitre-front-*.bundle >/dev/null && echo "bundle prerequisite: OK"
git -C "$REPO" -c fetch.fsckObjects=true fetch -q "$HERE"/gravitre-front-*.bundle "front/t-30aeb77:$REF"
[ "$(git -C "$REPO" rev-parse "$REF")" = "$HEAD_EXPECTED" ] && echo "bundle head: OK"
[ "$(git -C "$REPO" rev-parse "$REF^{tree}")" = "$TREE_EXPECTED" ] && echo "bundle tree: OK"
[ "$(git -C "$REPO" rev-list --count "$BASE..$REF")" = 10 ] && echo "10 commit(s): OK"
diff <(git -C "$REPO" rev-list --reverse "$BASE..$REF") "$HERE/ordered-commits.txt" && echo "commit order: OK"
[ -z "$(git -C "$REPO" diff --name-only "$BASE" "$REF" | grep -vE '^(apps/web/|apps/desktop/|e2e/front-journey/|playwright\.front-journey\.config\.ts$|docs/delivery/(FRONT_001_CONTRAST_COMPARISONS|FRONT_002_CAPABILITY_MAP|FRONT_006_DESKTOP_RUNBOOK|FRONT_QA_MATRICES|FRONT_T4_VERIFICATION)\.md$|docs/delivery/front-001-contrast/|docs/delivery/front-t4-evidence/)')" ] && echo "only Front paths change: OK"
WT="$(mktemp -d)/front-t-30aeb77"
git -C "$REPO" -c core.hooksPath=/dev/null worktree add -q --detach "$WT" "$BASE"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$pre" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$pre  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "pre-images: $n OK"
git -C "$WT" -c core.hooksPath=/dev/null -c user.name=verify -c user.email=verify@example.invalid am -q "$HERE"/patches/*.patch
[ "$(git -C "$WT" rev-parse 'HEAD^{tree}')" = "$TREE_EXPECTED" ] && echo "patch tree: OK"
n=0; while read -r pre post path; do [ "$pre" = "#" ] && continue
  if [ "$post" = "-" ]; then [ ! -e "$WT/$path" ]; else echo "$post  $WT/$path" | sha256sum -c --quiet; fi; n=$((n+1)); done < "$HERE/files.sha256"; echo "post-images: $n OK"
git -C "$REPO" worktree remove --force "$WT"
echo "Delivery verified. Integrate with: git -C $REPO merge --ff-only $REF (or git am patches/*.patch)."
