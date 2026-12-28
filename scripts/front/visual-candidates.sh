#!/usr/bin/env bash
# Render candidate screenshots in all four reviewed setups (desktop Chromium, Firefox and WebKit, phone Chromium) for
# review, each next to its own reviewed picture.
# Review-only: nothing is compared and nothing becomes a baseline. Promotion needs a per-page, per-engine QA verdict
# (see e2e/front-journey/__screenshots__/REVIEW.md).
#
#   PLAYWRIGHT_BASE_URL=http://localhost:3005 scripts/front/visual-candidates.sh OUT_DIR
#
# OUT_DIR must be outside this repository checkout. PLAYWRIGHT_BASE_URL must be `next start` on a completed
# `next build` with the journey fixture env (a dev-server render is not baseline material); the script checks that
# the server answers with the BUILD_ID of the finished build in apps/web/.next. PLAYWRIGHT_BROWSERS_PATH must hold the pinned Chromium, Firefox and WebKit builds.
set -euo pipefail
out=${1:?usage: visual-candidates.sh OUT_DIR}
: "${PLAYWRIGHT_BASE_URL:?set PLAYWRIGHT_BASE_URL to a next start server}"
repo=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$out"
out=$(cd "$out" && pwd -P)
case "$out/" in "$(cd "$repo" && pwd -P)/"*) echo "OUT_DIR must be outside the repository checkout: $out" >&2; exit 2 ;; esac
cd "$repo"
reviewed=e2e/front-journey/__screenshots__

hashes() { (cd "$reviewed" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum); }

# The finished local production build, served by `next start`, not `next dev`. The page's flight data names the build
# that served it ("b":"<BUILD_ID>"); a dev server names "development" and carries no HMR marker we could rely on.
build_id=$(cat apps/web/.next/BUILD_ID 2>/dev/null || true)
if [ -z "$build_id" ] || [ "$build_id" = development ]; then
  echo "no finished production build in apps/web/.next (run next build first)" >&2; exit 2
fi
page=$(curl -fsS "$PLAYWRIGHT_BASE_URL/e2e/shots/goal-detail")
if ! grep -qF "\\\"b\\\":\\\"$build_id\\\"" <<<"$page"; then
  echo "PLAYWRIGHT_BASE_URL is not serving the finished build $build_id (a dev server, or another build); use next start" >&2; exit 2
fi

hashes > "$out/reviewed-hashes.before.txt"
FJ_ENGINES=all FJ_CANDIDATES="$out" npx playwright test -c playwright.front-journey.config.ts \
  e2e/front-journey/visual-baselines.spec.ts --project=desktop-chromium --project=mobile-chromium --project=desktop-firefox --project=desktop-webkit \
  --update-snapshots=all --trace off --reporter=line
hashes > "$out/reviewed-hashes.after.txt"
if ! cmp -s "$out/reviewed-hashes.before.txt" "$out/reviewed-hashes.after.txt"; then
  diff "$out/reviewed-hashes.before.txt" "$out/reviewed-hashes.after.txt" >&2 || true
  echo "reviewed baselines changed during the capture" >&2; exit 1
fi

node -e '
const { chromium, firefox, webkit } = require("@playwright/test")
;(async () => {
  const v = { source: process.argv[1], server: process.argv[3], buildId: process.argv[4], reviewOnly: true }
  for (const [name, type] of [["desktop-chromium", chromium], ["mobile-chromium", chromium], ["desktop-firefox", firefox], ["desktop-webkit", webkit]]) {
    const b = await type.launch(); v[name] = `${type.name()} ${b.version()}`; await b.close()
  }
  require("fs").writeFileSync(process.argv[2], JSON.stringify(v, null, 1))
})()' "$(git rev-parse HEAD)" "$out/BROWSER.candidate.json" "$PLAYWRIGHT_BASE_URL" "$build_id"

node scripts/front/visual-review-sheet.mjs "$out" "$out/review.html"
echo "review-only candidates in $out (reviewed files unchanged: $(wc -l < "$out/reviewed-hashes.after.txt") hashed)"
