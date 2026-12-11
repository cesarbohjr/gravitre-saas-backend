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
echo 'Starting disposable issuer and database'
if "$cli" start >"$d/start.log" 2>&1; then
  :
else
  rc=$?
  category=unclassified
  if grep -Fqi 'no space left on device' "$d/start.log"; then
    category=storage
  elif grep -Eqi 'manifest unknown|pull access denied|toomanyrequests' "$d/start.log"; then
    category=image-pull
  elif grep -Eqi 'unhealthy|health check' "$d/start.log"; then
    category=health-check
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
