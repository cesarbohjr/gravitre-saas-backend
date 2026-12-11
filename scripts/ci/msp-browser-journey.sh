#!/usr/bin/env bash
# GVT-MSP-02: signed-in MSP onboarding in a real browser against the disposable
# stack that qualify-msp-first-client.sh bootstraps and verifies (PostgreSQL and
# the pinned gotrue:v2.197.0 Auth container). The backend and web app run from
# this exact commit on loopback; a firewall per service user rejects any other
# destination. Nothing here deploys or reaches a hosted project.
set -euo pipefail
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/development
test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
test "$(node --version)" = v22.22.0
state=$(mktemp)
MSP_BOOTSTRAP_ONLY=1 MSP_BOOTSTRAP_STATE="$state" bash scripts/ci/qualify-msp-first-client.sh
d=$(cat "$state")
test -d "$d/stack" && test -f "$d/config/local.json"
cli="$d/bin/supabase"
j="$d/journey"
users=(mspapi mspweb mspbrowser)
cleanup() {
  for user in "${users[@]}"; do sudo pkill -u "$user" >/dev/null 2>&1 || true; done
  "$cli" stop --no-backup --workdir "$d/stack" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo 'Installing the exact-commit web app, backend and pinned browser'
df -Ph / /tmp | awk 'NR>1 {print "free before install:", $6, $4}'
mkdir -p "$j/src" "$j/out"
git archive HEAD package.json pnpm-lock.yaml playwright.msp-local.config.ts e2e apps/web backend scripts/ci |
  tar xf - -C "$j/src"
npm install -g --silent pnpm@10.28.0
test "$(pnpm --version)" = 10.28.0
(cd "$j/src" && pnpm install --silent --frozen-lockfile --ignore-scripts &&
  pnpm --dir apps/web install --silent --frozen-lockfile) >"$j/install.log" 2>&1 || {
  tail -n 40 "$j/install.log"; echo 'Dependency install failed'; exit 1; }
export PLAYWRIGHT_BROWSERS_PATH="$j/browsers"
(cd "$j/src" && node node_modules/@playwright/test/cli.js install --with-deps chromium) >>"$j/install.log" 2>&1 || {
  tail -n 40 "$j/install.log"; echo 'Browser install failed'; exit 1; }
python -m venv --copies "$j/venv"
"$j/venv/bin/pip" install -q --no-cache-dir -r "$j/src/backend/requirements.txt" 'psycopg[binary]==3.2.9' >>"$j/install.log" 2>&1 || {
  tail -n 40 "$j/install.log"; echo 'Backend install failed'; exit 1; }

df -Ph / /tmp | awk 'NR>1 {print "free after install:", $6, $4}'
# One service user each, so egress is attributed per service. The API server, which
# carries every data request, must make no nonlocal attempt at all. The web dev
# server (Google Fonts download, which falls back to a local font) and the
# browser (third-party tags) are blocked the same way; their attempts are logged
# by destination and reported, never allowed.
sudo groupadd --system mspjourney
for user in "${users[@]}"; do
  sudo useradd --system --no-create-home --shell /usr/sbin/nologin --gid mspjourney "$user"
done
install -d -m 770 "$j/home-app" "$j/home-browser"
install -m 640 "$d/config/local.json" "$j/local.json"
sudo chown -R mspweb:mspjourney "$j/src" "$j/browsers" "$j/home-app" "$j/local.json"
sudo chown -R mspbrowser:mspjourney "$j/home-browser" "$j/out"
sudo chmod -R g+rwX "$j/src" "$j/browsers"
sudo chmod 770 "$j/out"
sudo chmod 770 "$j/home-app"
for user in "${users[@]}"; do
  chain=$(echo "$user" | tr a-z A-Z)
  uid=$(id -u "$user")
  for fw in iptables ip6tables; do
    sudo "$fw" -N "$chain"
    sudo "$fw" -I OUTPUT 1 -m owner --uid-owner "$uid" -j "$chain"
    sudo "$fw" -A "$chain" -o lo -j ACCEPT
  done
  for port in 54321 54322; do
    sudo iptables -A "$chain" -p tcp -m conntrack --ctorigdst 127.0.0.1 --ctorigdstport "$port" -j ACCEPT
  done
  for fw in iptables ip6tables; do
    sudo "$fw" -A "$chain" -j LOG --log-prefix "$chain-DENY "
    sudo "$fw" -A "$chain" -j REJECT
  done
done

nodebin=$(dirname "$(command -v node)")
eval "$(python - "$d/config/local.json" <<'PY'
import json, shlex, sys
c = json.load(open(sys.argv[1]))
assert c["API_URL"] == "http://127.0.0.1:54321"
for name, key in [("SB_URL", "API_URL"), ("SB_ANON", "ANON_KEY"), ("SB_SERVICE", "SERVICE_ROLE_KEY"), ("SB_JWT", "JWT_SECRET")]:
    print(f"{name}={shlex.quote(c[key])}")
PY
)"
common=(PATH="$nodebin:/usr/bin:/bin" NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
  SUPABASE_URL="$SB_URL" SUPABASE_ANON_KEY="$SB_ANON" SUPABASE_SERVICE_ROLE_KEY="$SB_SERVICE"
  SUPABASE_JWT_SECRET="$SB_JWT" PUBLIC_APP_URL=http://localhost:3000)
sudo -u mspapi env -i "${common[@]}" HOME="$j/home-app" APP_ENV=dev DISABLE_CONNECTORS=true DISABLE_AI=true \
  STRIPE_SECRET_KEY= BILLING_RECONCILIATION_ENABLED=false USAGE_SYNC_INTERVAL_SECONDS=0 \
  PYTHONPATH="$j/src/backend" PYTHONDONTWRITEBYTECODE=1 \
  bash -c 'cd "$1/src/backend" && exec "$1/venv/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port 8000' \
  _ "$j" >"$j/backend.log" 2>&1 &
# The isolated-acceptance flag routes same-origin /auth/v1 to the local issuer
# under the unchanged CSP (next.config.mjs); FASTAPI_BASE_URL keeps /api local.
sudo -u mspweb env -i "${common[@]}" HOME="$j/home-app" NODE_ENV=development NEXT_TELEMETRY_DISABLED=1 \
  NEXT_PUBLIC_SUPABASE_URL="$SB_URL" SUPABASE_PROJECT_URL="$SB_URL" NEXT_PUBLIC_SUPABASE_ANON_KEY="$SB_ANON" \
  NEXT_PUBLIC_SUPABASE_AUTH_URL=http://localhost:3000 FASTAPI_BASE_URL=http://127.0.0.1:8000 \
  BILLING_ACCEPTANCE_ISOLATED=1 NEXT_PUBLIC_PLAYWRIGHT_E2E=1 PLAYWRIGHT_E2E=1 NEXT_PUBLIC_APP_URL=http://localhost:3000 \
  bash -c 'cd "$1/src/apps/web" && exec node node_modules/next/dist/bin/next dev --port 3000' \
  _ "$j" >"$j/web.log" 2>&1 &
ready() {
  for _ in $(seq 1 120); do
    if curl -fsS --noproxy '*' -o /dev/null --max-time 120 "$1"; then return 0; fi
    sleep 2
  done
  return 1
}
if ! ready http://127.0.0.1:8000/health || ! ready http://localhost:3000/login ||
    ! ready http://localhost:3000/auth/v1/health; then
  tail -n 40 "$j/backend.log" "$j/web.log"
  echo 'Local services did not start; no browser result'
  exit 1
fi
test "$(curl -fsS --noproxy '*' http://localhost:3000/auth/v1/health | python -c 'import json,sys; print(json.load(sys.stdin)["version"])')" = v2.197.0
echo 'Backend, web app and same-origin Auth v2.197.0 ready on loopback'

rc=0
sudo -u mspbrowser env -i PATH="$nodebin:/usr/bin:/bin" HOME="$j/home-browser" NO_PROXY=localhost,127.0.0.1 \
  no_proxy=localhost,127.0.0.1 CI=1 PLAYWRIGHT_BROWSERS_PATH="$j/browsers" MSP_LOCAL_CONFIG="$j/local.json" \
  MSP_BACKEND_URL=http://127.0.0.1:8000 MSP_BROWSER_EVIDENCE="$j/out/evidence.json" \
  PLAYWRIGHT_BASE_URL=http://localhost:3000 \
  bash -c 'cd "$1/src" && exec node node_modules/@playwright/test/cli.js test -c playwright.msp-local.config.ts --output "$1/out/test-results"' \
  _ "$j" || rc=$?
mkdir -p "${GITHUB_WORKSPACE:?}/msp-browser-evidence"
sudo cp -r "$j/out/." "$GITHUB_WORKSPACE/msp-browser-evidence/" 2>/dev/null || true
sudo chown -R "$(id -u)" "$GITHUB_WORKSPACE/msp-browser-evidence"
if (( rc != 0 )); then
  tail -n 30 "$j/web.log" "$j/backend.log"
  echo "MSP browser journey failed (playwright exit $rc); no acceptance result"
  exit "$rc"
fi
python -c 'import json,sys; e=json.load(open(sys.argv[1])); print(json.dumps({"create_status": e["create"]["status"], "billing": e["create"]["body"]["billing"]["status"], "idempotency_key_sent": e["create"]["idempotency_key_sent"], "rival": e["rival"], "console_errors": len(e["console_errors"])}))' \
  "$GITHUB_WORKSPACE/msp-browser-evidence/evidence.json"
"$j/venv/bin/python" -I "$j/src/scripts/ci/msp_browser_readback.py" "$d/config/local.json" \
  "$GITHUB_WORKSPACE/msp-browser-evidence/evidence.json" | tee "$GITHUB_WORKSPACE/msp-browser-evidence/readback.json"
api_ok=1
for user in "${users[@]}"; do
  chain=$(echo "$user" | tr a-z A-Z)
  total=0
  for fw in iptables ip6tables; do
    n=$(sudo "$fw" -L "$chain" -vxn | awk '$3=="REJECT" {n+=$1} END {print n+0}')
    total=$((total + n))
  done
  # Destination address and port of each denied connection, from the kernel log.
  destinations=$(sudo dmesg 2>/dev/null | grep -o "$chain-DENY .*" | grep -o 'DST=[^ ]* .*DPT=[0-9]*' |
    sed -E 's/^DST=([^ ]*) .*DPT=([0-9]*)$/\1:\2/' | sort | uniq -c | sort -rn | head -n 12 | awk '{printf "%s%s x%s", sep, $2, $1; sep=", "}' || true)
  echo "denied packets $user: $total${destinations:+ (to $destinations)}"
  if [[ $user == mspapi ]] && (( total != 0 )); then api_ok=0; fi
done
fonts=$(grep -c 'from Google Fonts' "$j/web.log" || true)
echo "web dev server Google Fonts fallbacks: $fonts"
(( api_ok == 1 )) || { echo 'The API server attempted a nonlocal connection; no acceptance result'; exit 1; }
echo 'MSP browser journey passed: signed-in create, reload listing, tenant refusal and independent SQL readback.'
