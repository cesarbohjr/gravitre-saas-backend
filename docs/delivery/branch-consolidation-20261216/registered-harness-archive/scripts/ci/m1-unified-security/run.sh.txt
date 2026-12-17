#!/usr/bin/env bash
# Exact-candidate security evidence on a disposable, fully migrated Supabase stack.
set -euo pipefail
work=$PWD
candidate="$work/candidate"
output="$work/m1-security-evidence"
mkdir -p "$output"
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/qualification/m1-registered-evidence-20261213
test "$(git -C "$candidate" rev-parse HEAD)" = "${M1_CANDIDATE:?}"
test "$(git -C "$candidate" rev-parse HEAD^{tree})" = "${M1_TREE:?}"
scratch=$(mktemp -d /tmp/m1-security.XXXXXX)
stack=
phase=bootstrap
cleanup() {
  rc=$?
  if [[ ! -s "$output/verdict.json" ]]; then
    printf '{"checkout":"%s","tree":"%s","phase":"%s","runner_exit":%d,"passed":false,"m1_certified":false}\n' "$M1_CANDIDATE" "$M1_TREE" "$phase" "$rc" >"$output/verdict.json"
  fi
  if [[ -n "$stack" && -x "$stack/bin/supabase" ]]; then "$stack/bin/supabase" stop --no-backup --workdir "$stack/stack" >/dev/null 2>&1 || true; fi
  sudo rm -rf -- "$scratch"
}
trap cleanup EXIT
chmod 755 "$scratch"
(cd "$candidate" && MSP_QUALIFICATION_CANDIDATE="$M1_CANDIDATE" MSP_QUALIFICATION_TREE="$M1_TREE" MSP_BOOTSTRAP_ONLY=1 MSP_BOOTSTRAP_STATE="$scratch/state" bash scripts/ci/qualify-msp-first-client.sh)
stack=$(cat "$scratch/state")
[[ "$stack" =~ ^/tmp/msp-qualification\.[[:alnum:]]+$ ]]
test -s "$stack/config/local.json"
python scripts/ci/m1-isolated-evidence.py check-local "$stack/config/local.json"
phase=fixture_seed
# The security tests explicitly require these two synthetic org slugs.
docker exec -i supabase_db_stack psql -Xqw -h /var/run/postgresql -U postgres -d postgres -v ON_ERROR_STOP=1 <<'SQL'
INSERT INTO public.organizations (id,name,slug) VALUES
(gen_random_uuid(),'MSP isolation fixture A','msp-isolation-ci-customer-a'),
(gen_random_uuid(),'MSP isolation fixture B','msp-isolation-ci-customer-b');
SQL
phase=fixture_isolation
sudo useradd --system --no-create-home --shell /usr/sbin/nologin m1security
uid=$(id -u m1security)
# No Docker socket access for the test identity. The two legacy tests only use
# `supabase status -o env` for local connection discovery; expose the real
# bootstrap-generated status values, never fake an Auth/REST or SQL response.
install -d "$scratch/bin"
cat > "$scratch/bin/supabase" <<'PY'
#!/usr/bin/python3
import json, os, sys
if sys.argv[1:] != ['status','-o','env']:
    raise SystemExit(2)
config=json.load(open(os.environ['MSP_LOCAL_CONFIG']))
for k in ('API_URL','DB_URL','ANON_KEY','SERVICE_ROLE_KEY','JWT_SECRET'):
    print(k+'='+json.dumps(config[k]))
PY
chmod 755 "$scratch/bin/supabase"
sudo chown -R m1security "$stack/config"
for fw in iptables ip6tables; do
  sudo "$fw" -N M1SECURITY
  sudo "$fw" -I OUTPUT 1 -m owner --uid-owner "$uid" -j M1SECURITY
done
for port in 54321 54322; do
  sudo iptables -A M1SECURITY -p tcp -m conntrack --ctorigdst 127.0.0.1 --ctorigdstport "$port" -j ACCEPT
done
for fw in iptables ip6tables; do sudo "$fw" -A M1SECURITY -j REJECT; done
phase=security_cases
cat > "$scratch/launch.py" <<'PY'
import json, os, sys
from urllib.parse import urlsplit
c=json.load(open(os.environ['MSP_LOCAL_CONFIG']))
u=urlsplit(c['DB_URL'])
assert (u.hostname,u.port,u.path)==('127.0.0.1',54322,'/postgres')
assert c['API_URL']=='http://127.0.0.1:54321'
os.environ['MSP_TEST_DATABASE_URL']=c['DB_URL']
os.execv(sys.executable,[sys.executable,'-m','pytest','--noconftest','-p','no:cacheprovider','--tb=short','-q','--junitxml='+os.path.join(os.environ['HOME'],'security.xml'),
 'tests/integration/test_msp_owner_create.py','tests/integration/test_workspace_creation_registered.py','tests/integration/test_msp_database_security.py','tests/integration/test_msp_rest_isolation.py','tests/integration/test_msp_live_acceptance.py'])
PY
chmod 644 "$scratch/launch.py"
cd "$stack/backend"
rc=0
sudo -u m1security env -i PATH="$scratch/bin:/usr/bin:/bin" HOME="$stack/config" MSP_LOCAL_CONFIG="$stack/config/local.json" MSP_TEST_PROJECT_DIR="$stack/stack" PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$stack/venv/bin/python" "$scratch/launch.py" >"$scratch/test.log" 2>&1 || rc=$?
nonlocal=0
for fw in iptables ip6tables; do
  denied=$(sudo "$fw" -L M1SECURITY -vxn | awk '$3=="REJECT" {seen++; attempts+=$1} END {if(seen!=1) exit 2; print attempts+0}')
  nonlocal=$((nonlocal+denied))
done
phase=evidence
sudo python3 "$work/scripts/ci/m1-unified-security/reduce.py" "$stack/config/security.xml" "$M1_CANDIDATE" "$M1_TREE" "$rc" "$nonlocal" > "$output/verdict.json" || exit $?
cat "$output/verdict.json"
