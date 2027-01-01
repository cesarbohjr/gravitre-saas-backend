#!/usr/bin/env bash
# M2 slice 1: Voice start, Web approval, crash after the write, recovery, replay and readback, and
# slice 2: a connector sync or a real connection change before the approved write. On the disposable
# stack that qualify-msp-first-client.sh bootstraps. Slice 3: Voice drops and
# reconnects while the Goal waits for Web approval. Slice 4: a reviewer rejects it in Web. Slice 5: access is
# removed while it waits. Slice 6: the connected app is down, or stops answering after the write is sent. Slice 7: a run makes
# its first change and then loses the app before its second (goal-partial: the same for a saved Goal, with a restart). Slice 8: a person from another workspace asks for the same things.
# Usage: run.sh launch MINUTES | speed N | load N | restart | recovery | reconnect | denial | revoked | unavailable | timeout | partial | goal-partial | outsider | customer | normal N | sync | offboarding | rollback | rollback-staging | events | servers | talk | opening | overtalk [N] | matched [N] | same | recorded
# The API, web app and browser each run as their own user whose only reachable network is loopback.
# Nothing here deploys, reaches a hosted project or calls a paid model.
set -euo pipefail
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/development
test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
evidence="${GITHUB_WORKSPACE:?}/m2-evidence"
mkdir -p "$evidence"
state=$(mktemp)
MSP_BOOTSTRAP_ONLY=1 MSP_BOOTSTRAP_STATE="$state" bash scripts/ci/qualify-msp-first-client.sh
d=$(cat "$state")
j="$d/m2"
users=(m2api m2web m2browser)
cleanup() {
  for user in "${users[@]}"; do sudo pkill -u "$user" >/dev/null 2>&1 || true; done
  "$d/bin/supabase" stop --no-backup --workdir "$d/stack" >/dev/null 2>&1 || true
}
trap cleanup EXIT

mkdir -p "$j/src" "$j/out" "$j/home"
git archive HEAD package.json pnpm-lock.yaml playwright.m2-local.config.ts e2e apps/web backend scripts/ci scripts/release | tar xf - -C "$j/src"
if [[ -n ${M2_APP_FROM:-} ]]; then  # The same case against an earlier build of the API, for a before and after.
  git fetch -q --depth 1 origin "$M2_APP_FROM"
  rm -rf "$j/src/backend/app"
  git archive "$M2_APP_FROM" backend/app | tar xf - -C "$j/src"
  # Files this commit changed for another reason, in both builds, so one difference is compared. Paths, with spaces between.
  if [[ -n ${M2_APP_ALSO:-} ]]; then read -ra also <<<"$M2_APP_ALSO"; git archive HEAD "${also[@]}" | tar xf - -C "$j/src"; fi
fi
if [[ $1 == rollback ]]; then  # The API and website to go back to: files only, beside this commit's.
  git fetch -q --depth 1 origin "${M2_PREVIOUS_SHA:?}"
  mkdir -p "$j/previous"
  git archive "$M2_PREVIOUS_SHA" backend | tar xf - -C "$j/previous"
  rm -rf "$j/src/apps/web"
  git archive "$M2_PREVIOUS_SHA" package.json pnpm-lock.yaml apps/web | tar xf - -C "$j/src"
fi
if [[ $1 == rollback-staging ]]; then  # The API to go back to. No page is opened in this case.
  git fetch -q --depth 1 origin "${M2_PREVIOUS_SHA:?}"
  mkdir -p "$j/previous"
  git archive "$M2_PREVIOUS_SHA" backend | tar xf - -C "$j/previous"
fi
if [[ -n ${M2_BEFORE:-} ]]; then  # The build to compare with, beside this commit's: its own app files, this commit's test harness.
  git fetch -q --depth 1 origin "$M2_BEFORE"
  mkdir -p "$j/previous"
  cp -r "$j/src/backend" "$j/previous/backend"
  rm -rf "$j/previous/backend/app"
  git archive "$M2_BEFORE" backend/app | tar xf - -C "$j/previous"
  export M2_PREVIOUS_SHA="$M2_BEFORE"
fi
if [[ $1 == launch || $1 == rollback || $1 == rollback-staging || $1 == servers || $1 == events ]]; then
  sudo apt-get update -qq  # The runner's own list names packages that are gone.
  sudo apt-get install -y -qq redis-server >/dev/null
  redis-server --port 6399 --bind 127.0.0.1 --save '' --appendonly no --daemonize yes >/dev/null
fi
npm install -g --silent pnpm@10.28.0
export PLAYWRIGHT_BROWSERS_PATH="$j/browsers"
(
  python -m venv --copies "$j/venv"
  "$j/venv/bin/pip" install -q --no-cache-dir -r "$j/src/backend/requirements.txt" 'psycopg[binary]==3.2.9'
  if [[ $1 == load || $1 == launch ]]; then "$j/venv/bin/pip" install -q --no-cache-dir py-spy==0.4.1; fi
  if [[ $1 == recorded ]]; then  # A free recogniser that runs here, fetched before anything is cut off. Each file must be the one that was tried.
    "$j/venv/bin/pip" install -q --no-cache-dir sherpa-onnx==1.12.40 soundfile==0.13.1
    from=https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models
    model=sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8
    mkdir -p "$j/ears"
    curl -fsSL --retry 3 -o "$j/ears.tar.bz2" "$from/$model.tar.bz2"
    curl -fsSL --retry 3 -o "$j/ears/silero_vad.onnx" "$from/silero_vad.onnx"
    sha256sum --check --quiet <<EOF
32138e576b4f074155bb3c51f3a7c242c741948b5fce2c6e670cfbf43ccd4775  $j/ears.tar.bz2
9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6  $j/ears/silero_vad.onnx
EOF
    tar xjf "$j/ears.tar.bz2" -C "$j/ears" --strip-components=1 --no-same-owner
    rm "$j/ears.tar.bz2"
  fi
  # How the product counts words is a file it fetches once and keeps; the API can't reach outside here, so it is fetched now.
  mkdir -p "$j/tiktoken"
  TIKTOKEN_CACHE_DIR="$j/tiktoken" "$j/venv/bin/python" -c 'import tiktoken; tiktoken.get_encoding("o200k_base"); tiktoken.get_encoding("cl100k_base")'
) >"$j/pip.log" 2>&1 &
pip=$!
(
  cd "$j/src"
  pnpm install --silent --frozen-lockfile --ignore-scripts
  pnpm --dir apps/web install --silent --frozen-lockfile
  node node_modules/@playwright/test/cli.js install --with-deps chromium
) >"$j/node.log" 2>&1 || { tail -n 40 "$j/node.log"; echo 'Web install failed'; exit 1; }
wait "$pip" || { tail -n 40 "$j/pip.log"; echo 'Backend install failed'; exit 1; }

sudo groupadd --system m2journey
for user in "${users[@]}"; do
  sudo useradd --system --no-create-home --shell /usr/sbin/nologin --gid m2journey "$user"
  chain=${user^^}
  for fw in iptables ip6tables; do
    sudo "$fw" -N "$chain"
    sudo "$fw" -I OUTPUT 1 -m owner --uid-owner "$(id -u "$user")" -j "$chain"
    sudo "$fw" -A "$chain" -o lo -j ACCEPT
  done
  for port in 54321 54322; do  # the local database and Auth, published by Docker on loopback
    sudo iptables -A "$chain" -p tcp -m conntrack --ctorigdst 127.0.0.1 --ctorigdstport "$port" -j ACCEPT
  done
  for fw in iptables ip6tables; do
    sudo "$fw" -A "$chain" -j LOG --log-prefix "$chain-DENY "
    sudo "$fw" -A "$chain" -j REJECT
  done
done
sudo chgrp -R m2journey "$j"
# Only what the web app and browser must write is writable to them; the scripts root runs are not.
sudo chmod -R g+rX,g-w "$j"
sudo chmod -R g+w "$j/src/apps/web" "$j/out" "$j/home"
sudo find "$j/out" "$j/home" -type d -exec chmod 2770 {} +

nodebin=$(dirname "$(command -v node)")
if [[ $1 == recovery || $1 == joined || $1 == reconnect || $1 == denial || $1 == revoked || $1 == unavailable || $1 == timeout || $1 == cancel || $1 == partial || $1 == goal-partial || $1 == outsider || $1 == customer || $1 == rollback || $1 == events || $1 == talk || $1 == opening || $1 == overtalk || $1 == matched ]]; then
  eval "$(python - "$d/config/local.json" <<'PY'
import json, shlex, sys
c = json.load(open(sys.argv[1]))
assert c["API_URL"] == "http://127.0.0.1:54321"
for name, key in [("SB_URL", "API_URL"), ("SB_ANON", "ANON_KEY"), ("SB_SERVICE", "SERVICE_ROLE_KEY"), ("SB_JWT", "JWT_SECRET")]:
    print(f"{name}={shlex.quote(c[key])}")
PY
)"
  # The isolated-acceptance flag routes same-origin /auth/v1 to the local issuer under the unchanged CSP.
  web() { local mode=$1; shift; sudo -u m2web env -i PATH="$nodebin:/usr/bin:/bin" HOME="$j/home" NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 \
    SUPABASE_URL="$SB_URL" SUPABASE_ANON_KEY="$SB_ANON" SUPABASE_SERVICE_ROLE_KEY="$SB_SERVICE" SUPABASE_JWT_SECRET="$SB_JWT" \
    PUBLIC_APP_URL=http://localhost:3000 NODE_ENV="$mode" NODE_OPTIONS=--max-old-space-size=7000 NEXT_TELEMETRY_DISABLED=1 \
    NEXT_PUBLIC_SUPABASE_URL="$SB_URL" SUPABASE_PROJECT_URL="$SB_URL" NEXT_PUBLIC_SUPABASE_ANON_KEY="$SB_ANON" \
    NEXT_PUBLIC_SUPABASE_AUTH_URL=http://localhost:3000 FASTAPI_BASE_URL=http://127.0.0.1:8000 \
    BILLING_ACCEPTANCE_ISOLATED=1 NEXT_PUBLIC_PLAYWRIGHT_E2E=1 PLAYWRIGHT_E2E=1 NEXT_PUBLIC_APP_URL=http://localhost:3000 NEXT_PUBLIC_VOICE_WS_BASE=wss://localhost:8443 \
    bash -c 'umask 007; cd "$1/src/apps/web" && exec node node_modules/next/dist/bin/next "${@:2}"' _ "$j" "$@"; }
  if [[ $1 == matched ]]; then  # Its times are the page's own, and a development site draws several times slower.
    web production build >"$j/web.log" 2>&1 || { tail -n 40 "$j/web.log"; echo 'The web app did not build'; exit 1; }
    web production start --port 3000 >>"$j/web.log" 2>&1 &
  else
    web development dev --port 3000 >"$j/web.log" 2>&1 &
  fi
  curl -fsS --noproxy '*' -o /dev/null --retry 60 --retry-delay 2 --retry-all-errors --max-time 180 http://localhost:3000/login || {
    tail -n 40 "$j/web.log"; echo 'The web app did not start'; exit 1; }
fi

journey() {
  sudo env -i PATH="$nodebin:/usr/bin:/bin" HOME="$j/home" CI=1 NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 \
    PYTHONDONTWRITEBYTECODE=1 PLAYWRIGHT_BROWSERS_PATH="$j/browsers" MSP_LOCAL_CONFIG="$d/config/local.json" \
    DOCKER_HOST="${DOCKER_HOST:-}" M2_OUT="$j/out" TIKTOKEN_CACHE_DIR="$j/tiktoken" M2_API_USER=m2api M2_BROWSER_USER=m2browser M2_PREVIOUS="$j/previous" M2_PREVIOUS_SHA="${M2_PREVIOUS_SHA:-}" M2_API_PROCESSES="${M2_API_PROCESSES:-1}" M2_LOOK="${M2_LOOK:-}" M2_CHAT="${M2_CHAT:-}" M2_CONTROL="${M2_CONTROL:-}" M2_PAGES_APART="${M2_PAGES_APART:-}" M2_PAGES_SERVER="${M2_PAGES_SERVER:-}" M2_BEFORE="${M2_BEFORE:-}" M2_AFTER_SHA="$(git rev-parse HEAD)" M2_FIRST="${M2_FIRST:-}" M2_EARS_MODEL="$j/ears" \
    "$j/venv/bin/python" "$j/src/scripts/ci/m2/journey.py" "$@"
}
rc=0
journey seed "$1"
journey "$@" || rc=$?
sudo cp "$j/out/evidence.json" "$evidence/evidence.json" || rc=1
for extra in profile.txt py-spy.log stages.jsonl stages2.jsonl probe.jsonl layers.jsonl; do if sudo test -f "$j/out/$extra"; then sudo cp "$j/out/$extra" "$evidence/"; fi; done
sudo chown "$(id -u)" "$evidence"/*
{ git rev-parse HEAD 'HEAD^{tree}'; echo "API from ${M2_APP_FROM:-this commit}: $(git rev-parse "${M2_APP_FROM:-HEAD}:backend/app")"; [ -z "${M2_APP_ALSO:-}" ] || echo "but with this commit's $M2_APP_ALSO"; echo "Chat settings: ${M2_CHAT:-the defaults, live path off}"; [ -z "${M2_LOOK:-}" ] || echo "Recorded which code held the interpreter in the burst: its ratio can't be compared"; } >"$evidence/source.txt"
for user in "${users[@]}"; do
  chain=${user^^}
  total=0
  for fw in iptables ip6tables; do
    total=$((total + $(sudo "$fw" -L "$chain" -vxn | awk '$3=="REJECT" {n+=$1} END {print n+0}')))
  done
  to=$(sudo dmesg 2>/dev/null | grep -o "$chain-DENY .*" | sed -nE 's/.*DST=([^ ]*) .*DPT=([0-9]*).*/\1:\2/p' |
    sort | uniq -c | sort -rn | head -n 12 | awk '{printf "%s%s x%s", sep, $2, $1; sep=", "}' || true)
  echo "blocked nonlocal packets, $user: $total${to:+ ($to)}"
done | tee "$evidence/egress.txt"
if (( rc != 0 )); then
  shown() { sudo tail -n 60 "$1" | sed -E 's/(access_token=)[^& "]+/\1.../g'; }  # The server logs whole addresses.
  shown "$j/out/api.log"
  for other in api2 api3; do if sudo test -f "$j/out/$other.log"; then echo "--- $other"; shown "$j/out/$other.log"; fi; done
  echo "M2 journey failed (exit $rc)"
  exit "$rc"
fi
echo 'M2 journey passed'
