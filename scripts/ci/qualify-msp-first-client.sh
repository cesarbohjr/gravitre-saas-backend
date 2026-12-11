#!/usr/bin/env bash
set -euo pipefail
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/development
test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
git show -s --format='source %H tree %T'
test "$(docker version --format '{{.Server.Version}}')" = 28.5.1
test -z "$(docker ps -aq)"
test "$(df -Pk /tmp | awk 'END{print $4}')" -ge 8388608
d=$(mktemp -d /tmp/msp-qualification.XXXXXX)
chmod 755 "$d"
mkdir "$d/bin" "$d/stack"
git archive HEAD backend supabase/migrations | tar xf - -C "$d"
url=https://github.com/supabase/cli/releases/download/v2.121.0/supabase_2.121.0_linux_amd64.tar.gz
curl -fsSL "$url" -o "$d/cli.tar.gz"
echo "4b481189efbdc57cf2d37bdee5f1a0d29574314398564b32a6dfb76c0fcf275f  $d/cli.tar.gz" | sha256sum -c -
tar xzf "$d/cli.tar.gz" -C "$d/bin" supabase
cli="$d/bin/supabase"
test "$("$cli" --version)" = 2.121.0
python -m venv --copies "$d/venv"
"$d/venv/bin/pip" install -q -r "$d/backend/requirements-core.txt" pytest==8.3.5 'psycopg[binary]==3.2.9'
cd "$d/stack"
"$cli" init >/dev/null
mkdir -p supabase/migrations
cp "$d"/supabase/migrations/*.sql supabase/migrations/
test "$(find supabase/migrations -name '20261019120000_*.sql' | wc -l)" -eq 1
trap '"$cli" stop --no-backup >/dev/null 2>&1 || true' EXIT
touch "$d/start.log" "$d/migrate.log" "$d/test.log"
chmod 600 "$d/start.log" "$d/migrate.log" "$d/test.log"
# Warm only the pinned Auth image. Leave registry fallback to the CLI on a miss.
auth_image=public.ecr.aws/supabase/gotrue:v2.197.0
install -d -m 700 "$d/anonymous-docker"
for attempt in 1 2; do
  if timeout 60s env -i PATH="$PATH" HOME="$d/anonymous-docker" DOCKER_HOST="${DOCKER_HOST:?}" \
      docker --config "$d/anonymous-docker" pull "$auth_image" >"$d/start.log" 2>&1; then
    if docker image inspect "$auth_image" >/dev/null 2>&1; then
      echo 'Auth image prefetch: cached'
    else
      echo 'Auth image prefetch: cache unconfirmed; continuing with CLI resolution'
    fi
    break
  fi
  if ! grep -Eqi 'toomanyrequests|too many requests' "$d/start.log"; then
    echo 'Auth image prefetch: unavailable; continuing with CLI resolution'
    break
  fi
  if [[ $attempt == 2 ]]; then
    echo 'Auth image prefetch: throttle budget exhausted; continuing with CLI resolution'
    break
  fi
  sleep 8
done
echo 'Starting disposable issuer and database'
start_time=$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)
if "$cli" start >"$d/start.log" 2>&1; then
  :
else
  rc=$?
  # Docker retains recent events even if the CLI already removed a container.
  if ! timeout 5s docker events --since "$start_time" --until "$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)" \
      --filter type=container --format '{{.Actor.Attributes.name}}|{{.Action}}|{{index .Actor.Attributes "exitCode"}}' 2>/dev/null |
    awk -F '|' '
      BEGIN { n=split("db auth rest kong storage realtime studio meta edge_runtime analytics vector imgproxy inbucket pooler", names, " ");
              for (i=1;i<=n;i++) service["supabase_" names[i] "_stack"]=names[i] }
      $1 in service && $2 ~ /^(create|start|die|destroy|oom|health_status: (healthy|unhealthy|starting))$/ {
        key=service[$1] " " $2
        if ($2=="die" && $3 ~ /^[0-9][0-9]?[0-9]?$/ && $3+0<=255) key=key " exit=" ($3+0)
        if (!seen[key]++ && count++ < 64) print "Startup event:", key
      }
      END { if (!count) print "Startup events: no matching retained events" }
    '; then
    echo 'Startup event query incomplete'
  fi
  category=unclassified
  if grep -Fqi 'no space left on device' "$d/start.log"; then
    category=storage
  elif grep -Eqi 'manifest unknown|pull access denied|toomanyrequests|too many requests' "$d/start.log"; then
    category=image-pull
  elif grep -Eqi 'unhealthy|health check' "$d/start.log"; then
    category=health-check
  fi
  if [[ $category == image-pull ]]; then
    python - "$d/start.log" <<'PY'
import re
import sys

# Exact public tags from the pinned CLI v2.121.0 service Dockerfile.
images = """postgres:17.11.0.004 postgres:15.19.0.004 postgres:14.1.0.89
kong:2.8.1 mailpit:v1.31.3 postgrest:v16.4 postgres-meta:v0.100.0
studio:2026.10.12-sha-3699278 imgproxy:v3.26.0 edge-runtime:v1.77.4
vector:0.58.0-alpine supavisor:2.9.13 gotrue:v2.197.0 realtime:v2.143.4
storage-api:v1.82.1 logflare:1.53.0""".split()
reasons = {"throttled": "toomanyrequests|too many requests",
           "manifest-unavailable": "manifest unknown",
           "pull-denied": "pull access denied"}
seen = set()
with open(sys.argv[1], errors="replace") as log:
    for line in log:
        # CLI joins registry failures as "<reference>: <error>" per line.
        matches = [image for image in images if "/" + image + ": " in line]
        for reason, pattern in reasons.items():
            if re.search(pattern, line, re.I):
                seen.add((matches[0] if len(matches) == 1 else "unattributed", reason))
for image, reason in sorted(seen):
    print(f"Image pull diagnostic: {image} {reason}", file=sys.stderr)
PY
  fi
  printf 'Disposable stack startup failed (exit %d, category %s).\n' "$rc" "$category" >&2
  exit "$rc"
fi
echo 'Applying repository migrations to local database'
"$cli" db reset --local >"$d/migrate.log" 2>&1
sudo useradd --system --no-create-home --shell /usr/sbin/nologin mspfixture
uid=$(id -u mspfixture)
install -d -m 700 "$d/config"
"$cli" status -o env 2>/dev/null | python -c 'import json,sys; keys={"DB_URL","API_URL","SERVICE_ROLE_KEY","ANON_KEY","JWT_SECRET"}; vals=dict(s.strip().split("=",1) for s in sys.stdin if "=" in s); print(json.dumps({k:vals[k].strip(chr(34)) for k in keys}))' > "$d/config/local.json"
chmod 600 "$d/config/local.json"
sudo chown -R mspfixture "$d/config"
# OUTPUT sees Docker-published packets after DNAT. Permit only connections
# originally made to the two local test ports; count all other attempts.
for fw in iptables ip6tables; do
  sudo "$fw" -N MSPFIXTURE
  sudo "$fw" -I OUTPUT 1 -m owner --uid-owner "$uid" -j MSPFIXTURE
done
for port in 54321 54322; do
  sudo iptables -A MSPFIXTURE -p tcp -m conntrack --ctorigdst 127.0.0.1 --ctorigdstport "$port" -j ACCEPT
done
for fw in iptables ip6tables; do sudo "$fw" -A MSPFIXTURE -j REJECT; done
cd "$d/backend"
rc=0
sudo -u mspfixture env -i PATH=/usr/bin:/bin HOME="$d/config" MSP_LOCAL_CONFIG="$d/config/local.json" \
  PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  "$d/venv/bin/python" -m pytest --noconftest -p no:cacheprovider --tb=no -q \
  tests/integration/test_msp_owner_create.py >"$d/test.log" 2>&1 || rc=$?
for fw in iptables ip6tables; do
  sudo "$fw" -L MSPFIXTURE -vxn | awk '$3=="REJECT" {seen++; attempts+=$1} END {print "denied packets:",attempts+0; exit !(seen==1 && attempts==0)}'
done
if (( rc != 0 )); then echo "MSP qualification failed (pytest exit $rc); no acceptance result"; exit "$rc"; fi
grep -Eq '^1 passed([, ]|$)' "$d/test.log"
echo 'MSP owner/create/readback and recovery passed; zero nonlocal application packets.'
