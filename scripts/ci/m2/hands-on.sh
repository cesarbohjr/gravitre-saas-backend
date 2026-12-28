#!/usr/bin/env bash
# The M2 journey's local stack, kept open for a person: section G of docs/delivery/FRONT_HUMAN_VERIFICATION_CHECKLIST.md.
# Usage, from a clean checkout of the candidate:  bash scripts/ci/m2/hands-on.sh <full commit>
# Needs 64-bit Linux on Intel or AMD (on Windows 11, Ubuntu in WSL 2), Docker with no containers, Node 22, Python 3.12,
# pnpm 10.28 and 25 GB of free disk in /tmp. The tester uses their own browser and screen reader on http://localhost:3000.
# Synthetic data and people only. Everything listens on this computer only. Setting up needs the internet, for packages,
# the database images and the database tool. After that nothing is deployed, no hosted project is used and no paid service is called.
# This starts the product; it never decides whether the screen-reader test passed.
set -euo pipefail
candidate=${1:?Give the full commit to test}
cd "$(git rev-parse --show-toplevel)"
[[ $candidate =~ ^[0-9a-f]{40}$ && $(git rev-parse HEAD) == "$candidate" ]] || { echo "This checkout is not at $candidate" >&2; exit 1; }
[[ -z $(git status --porcelain) ]] || { echo 'This checkout has changes. Use a clean one.' >&2; exit 1; }
[[ $(uname -sm) == 'Linux x86_64' ]] || { echo 'This needs 64-bit Linux on Intel or AMD.' >&2; exit 1; }
[[ $(node -p 'process.versions.node.split(".")[0]') == 22 ]] || { echo 'This needs Node 22.' >&2; exit 1; }
[[ $(python3.12 -c 'import sys; print("%d.%d" % sys.version_info[:2])') == 3.12 ]] || { echo 'This needs Python 3.12.' >&2; exit 1; }
[[ -z $(docker ps -aq) ]] || { echo 'Docker has other containers. They could clash with the test database, so this stops here.' >&2; exit 1; }
(( $(df -Pk /tmp | awk 'END{print $4}') >= 25000000 )) || { echo 'This needs 25 GB free in /tmp.' >&2; exit 1; }
for port in 3000 8000 18555 18557 54321 54322; do
  if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then echo "Port $port is in use." >&2; exit 1; fi
done

j=$(mktemp -d /tmp/m2-hands-on.XXXXXX)
mkdir -p "$j/src" "$j/out" "$j/home"
git rev-parse HEAD 'HEAD^{tree}' >"$j/out/source.txt"
d='' web='' net=m2-hands-on
cleanup() {
  [[ -z $web ]] || kill "$web" 2>/dev/null || true
  [[ -z $d ]] || "$d/bin/supabase" stop --no-backup --workdir "$d/stack" >/dev/null 2>&1 || true
  # Only what this script made. The recorded evidence in out/ stays.
  [[ $d != /tmp/msp-qualification.* ]] || rm -rf "$d"
  rm -rf "$j/src" "$j/venv" "$j/home" "$j/out/tester-sheet.txt"  # The sheet has the test sign-ins.
  docker network rm "$net" >/dev/null 2>&1 || true
}
trap cleanup EXIT

python3.12 -m venv --copies "$j/venv"
export PATH="$j/venv/bin:$PATH" DOCKER_HOST=${DOCKER_HOST:-unix:///var/run/docker.sock}
export SUPABASE_TELEMETRY_DISABLED=1 DO_NOT_TRACK=1
# The CI bootstrap, unchanged except for the checks that it is running on GitHub's machine: the commit was checked above.
python - scripts/ci/qualify-msp-first-client.sh "$j/bootstrap.sh" <<'PY'
import sys
text = open(sys.argv[1]).read()
for line in ('  source "$(dirname "${BASH_SOURCE[0]}")/msp-qualification-source.sh"\n', "  verify_msp_qualification_source\n",
             "test \"$(docker version --format '{{.Server.Version}}')\" = 28.5.1\n"):
    assert text.count(line) == 1, line
    text = text.replace(line, "  :\n")
# The database would otherwise listen on every network this computer is on.
for call in ('"$cli" start', '"$cli" db reset --local'):
    assert text.count(call + ' ') == 1, call
    text = text.replace(call + ' ', call + ' --network-id m2-hands-on ')
open(sys.argv[2], "w").write(text)
PY
docker network create -o com.docker.network.bridge.host_binding_ipv4=127.0.0.1 "$net" >/dev/null
env -u M1_MIGRATION_ONLY MSP_BOOTSTRAP_ONLY=1 MSP_BOOTSTRAP_STATE="$j/state" bash "$j/bootstrap.sh"
d=$(cat "$j/state")
[[ -z $(docker ps --format '{{.Ports}}' | grep -E '(0\.0\.0\.0|\[::\]|:::)') ]] || { echo 'The test database is open to the network, so this stops here.' >&2; exit 1; }

echo 'Installing the web app and the server. This takes a few minutes.'
git archive HEAD package.json pnpm-lock.yaml apps/web backend scripts/ci | tar xf - -C "$j/src"
pip install -q --no-cache-dir -r "$j/src/backend/requirements.txt" 'psycopg[binary]==3.2.9' >"$j/pip.log" 2>&1 &
pip=$!
pnpm --dir "$j/src/apps/web" install --silent --frozen-lockfile >"$j/node.log" 2>&1 || { tail -n 40 "$j/node.log"; exit 1; }
wait "$pip" || { tail -n 40 "$j/pip.log"; exit 1; }

eval "$(python - "$d/config/local.json" <<'PY'
import json, shlex, sys
c = json.load(open(sys.argv[1]))
assert c["API_URL"] == "http://127.0.0.1:54321"
for name, key in [("SB_URL", "API_URL"), ("SB_ANON", "ANON_KEY"), ("SB_SERVICE", "SERVICE_ROLE_KEY"), ("SB_JWT", "JWT_SECRET")]:
    print(f"{name}={shlex.quote(c[key])}")
PY
)"
cd "$j/src/apps/web"
# The same settings as run.sh.
env -i PATH="$PATH" HOME="$j/home" NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 \
  SUPABASE_URL="$SB_URL" SUPABASE_ANON_KEY="$SB_ANON" SUPABASE_SERVICE_ROLE_KEY="$SB_SERVICE" SUPABASE_JWT_SECRET="$SB_JWT" \
  PUBLIC_APP_URL=http://localhost:3000 NODE_ENV=development NEXT_TELEMETRY_DISABLED=1 \
  NEXT_PUBLIC_SUPABASE_URL="$SB_URL" SUPABASE_PROJECT_URL="$SB_URL" NEXT_PUBLIC_SUPABASE_ANON_KEY="$SB_ANON" \
  NEXT_PUBLIC_SUPABASE_AUTH_URL=http://localhost:3000 FASTAPI_BASE_URL=http://127.0.0.1:8000 \
  BILLING_ACCEPTANCE_ISOLATED=1 NEXT_PUBLIC_PLAYWRIGHT_E2E=1 PLAYWRIGHT_E2E=1 NEXT_PUBLIC_APP_URL=http://localhost:3000 \
  node node_modules/next/dist/bin/next dev --hostname localhost --port 3000 >"$j/web.log" 2>&1 &
web=$!
curl -fsS --noproxy '*' -o /dev/null --retry 60 --retry-delay 2 --retry-all-errors --max-time 180 http://localhost:3000/login ||
  { tail -n 40 "$j/web.log"; exit 1; }

journey() {
  env -i PATH="$PATH" HOME="$j/home" NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 PYTHONDONTWRITEBYTECODE=1 \
    MSP_LOCAL_CONFIG="$d/config/local.json" M2_OUT="$j/out" python "$j/src/scripts/ci/m2/journey.py" "$@"
}
journey seed
rc=0
journey hands-on || rc=$?
echo "What the system recorded: $j/out/evidence.json"
exit "$rc"
