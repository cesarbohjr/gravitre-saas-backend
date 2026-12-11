#!/usr/bin/env bash
# Render Firefox and WebKit candidate screenshots for review, next to the reviewed Chromium baselines.
# Nothing is compared and nothing becomes a baseline: images go to OUT_DIR, never e2e/front-journey/__screenshots__.
#
#   PLAYWRIGHT_BASE_URL=http://localhost:3005 scripts/front/visual-candidates.sh OUT_DIR
#
# PLAYWRIGHT_BASE_URL must be `next start` on a completed `next build` with the journey fixture env (a dev-server
# render is not a baseline). PLAYWRIGHT_BROWSERS_PATH must hold the pinned Firefox and WebKit builds.
set -euo pipefail
out=${1:?usage: visual-candidates.sh OUT_DIR}
: "${PLAYWRIGHT_BASE_URL:?set PLAYWRIGHT_BASE_URL to a next start server}"
repo=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$out"
out=$(cd "$out" && pwd)
cd "$repo"
before=$(git status --porcelain -- e2e/front-journey/__screenshots__)

FJ_ENGINES=all FJ_CANDIDATES="$out" npx playwright test -c playwright.front-journey.config.ts \
  e2e/front-journey/visual-baselines.spec.ts --project=desktop-firefox --project=desktop-webkit \
  --update-snapshots=all --trace off --reporter=line

node -e '
const { firefox, webkit } = require("@playwright/test")
;(async () => {
  const v = { source: process.argv[1] }
  for (const [name, type] of [["desktop-firefox", firefox], ["desktop-webkit", webkit]]) {
    const b = await type.launch(); v[name] = `${type.name()} ${b.version()}`; await b.close()
  }
  require("fs").writeFileSync(process.argv[2], JSON.stringify(v, null, 1))
})()' "$(git rev-parse HEAD)" "$out/BROWSER.candidate.json"

# The reviewed baselines must be exactly as they were.
[ "$(git status --porcelain -- e2e/front-journey/__screenshots__)" = "$before" ] || { echo "reviewed baselines changed" >&2; exit 1; }
node scripts/front/visual-review-sheet.mjs "$out" "$out/review.html"
