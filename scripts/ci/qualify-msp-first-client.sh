#!/usr/bin/env bash
set -euo pipefail
if [[ ${M1_MIGRATION_ONLY:-} == 1 ]]; then
  test "${RUNNER_ENVIRONMENT:?}" = github-hosted
  case "${GITHUB_REF:?}" in
    refs/heads/development) ;;
    *) echo 'Unregistered disposable migration qualification ref' >&2; exit 1 ;;
  esac
  test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
  git diff --quiet HEAD --
  git show -s --format='source %H tree %T'
else
  source "$(dirname "${BASH_SOURCE[0]}")/msp-qualification-source.sh"
  verify_msp_qualification_source
fi
source_commit=$(git rev-parse HEAD)
source_tree=$(git rev-parse 'HEAD^{tree}')
migration_tree=$(git rev-parse HEAD:supabase/migrations)
test "$(docker version --format '{{.Server.Version}}')" = 28.5.1
test -z "$(docker ps -aq)"
test "$(df -Pk /tmp | awk 'END{print $4}')" -ge 8388608
d=$(mktemp -d /tmp/msp-qualification.XXXXXX)
chmod 755 "$d"
mkdir "$d/bin" "$d/stack"
git archive HEAD backend supabase/migrations | tar xf - -C "$d"
# The replay must cover exactly the migrations tracked at this commit. Count them
# from git rather than pinning a number, so a new migration does not silently
# stop this job; the floor still rejects a truncated inventory.
tracked=$(git ls-tree --name-only HEAD -- supabase/migrations/ | grep -c '\.sql$')
(( tracked >= 330 ))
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
trap '"$cli" stop --no-backup >/dev/null 2>&1 || true' EXIT
touch "$d/start.log" "$d/migrate.log" "$d/test.log" "$d/seed.log"
chmod 600 "$d/start.log" "$d/migrate.log" "$d/test.log" "$d/seed.log"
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
# Storage initializes the storage schema required by repository migrations.
excluded=realtime,imgproxy,mailpit,postgres-meta,studio,edge-runtime,logflare,vector,supavisor
if "$cli" start --exclude "$excluded" >"$d/start.log" 2>&1; then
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
mkdir -p supabase/migrations
shopt -s nullglob
sources=("$d"/supabase/migrations/*.sql)
(( ${#sources[@]} == tracked ))
for source in "${sources[@]}"; do
  name=${source##*/}
  version=${name%%_*}
  if [[ $version < 20260529120000 ]]; then
    cp -- "$source" "supabase/migrations/$name"
  fi
done
prefix=(supabase/migrations/*.sql)
(( ${#prefix[@]} == 46 ))
test -f supabase/migrations/20260430100000_ml_models.sql
check_ledger() {
# Read the disposable database directly, before any authenticated API call.
ledger="$d/ledger.tsv"
install -m 600 /dev/null "$ledger" || return 1
local -a deadline=()
if [[ ${2:-full} == partial ]]; then deadline=(timeout 10s); fi
if ! "${deadline[@]}" docker exec -e PGOPTIONS=-cdefault_transaction_read_only=on supabase_db_stack \
    psql -XqAtw -h /var/run/postgresql -U postgres -d postgres -v ON_ERROR_STOP=1 \
    -c "SELECT current_setting('server_version_num')::int / 10000" \
    -c 'SELECT version FROM supabase_migrations.schema_migrations ORDER BY version COLLATE "C"' \
    >"$ledger" 2>/dev/null; then
  echo 'Migration ledger query failed'
  return 1
fi
python - "$1" "$ledger" "${2:-full}" <<'PY'
from collections import Counter
from pathlib import Path
import re
import sys

source = []
for path in Path(sys.argv[1]).glob("*.sql"):
    match = re.fullmatch(r"([0-9]+)(?:_.*)?\.sql", path.name)
    if not match:
        sys.exit("Migration source filename invalid")
    source.append(match[1])
source.sort()
rows = Path(sys.argv[2]).read_bytes().splitlines()
if not source or not rows or not re.fullmatch(rb"[1-9][0-9]{0,2}", rows[0]):
    sys.exit("Migration ledger metadata invalid")
major = int(rows[0])
installed = [row.decode("ascii", errors="replace") for row in rows[1:]]
expected, actual = Counter(source), Counter(installed)
missing = sum((expected - actual).values())
extra = sum((actual - expected).values())
source_duplicates = len(source) - len(expected)
ledger_duplicates = len(installed) - len(actual)
if sys.argv[3] == "partial":
    if source_duplicates:
        sys.exit("Migration source inventory invalid")
    prefix = 0
    for known, recorded in zip(source, installed):
        if known != recorded:
            break
        prefix += 1
    last = source[prefix - 1] if prefix else "none"
    following = source[prefix] if prefix < len(source) else "none"
    print(f"Partial ledger: source={len(source)} installed={len(installed)} consecutive={prefix} "
          f"outside_prefix={len(installed) - prefix} last_source_version={last} "
          f"next_source_version={following}")
    sys.exit(0)
print(f"PostgreSQL major={major} source={len(source)} installed={len(installed)} "
      f"missing={missing} extra={extra} source_duplicates={source_duplicates} "
      f"ledger_duplicates={ledger_duplicates}")
if source != installed or source_duplicates or ledger_duplicates:
    sys.exit("Migration ledger mismatch")
PY
}
migration_failure() {
  local stage=$1 rc=$2
  echo "Local migration failure: stage=$stage exit=$rc"
  python - supabase/migrations "$d/migrate.log" 2>/dev/null <<'PY' || echo 'Migration log evidence unavailable'
from pathlib import Path
import json
import re
import sys

versions = {}
for path in Path(sys.argv[1]).glob("*.sql"):
    match = re.fullmatch(r"([0-9]+)(?:_.*)?\.sql", path.name)
    if match:
        versions[f"Applying migration {path.name}..."] = match[1]
phases = {
    "Connecting to local database...": "connect",
    "Resetting local database...": "reset",
    "Recreating database...": "recreate",
    "Initialising schema...": "schema",
    "Initializing schema...": "schema",
    "Restarting containers...": "restart",
}
# Emit only recognized PostgreSQL error codes, never a free-form five-character value.
codes = set("08006 0A000 22001 22003 22007 22023 22P02 23502 23503 23505 23514 25001 "
            "25P02 28P01 2BP01 3D000 3F000 40001 40P01 42501 42601 42701 42703 42704 "
            "42710 42804 42830 42883 42P01 42P07 42P10 42P16 53000 53100 53200 53300 "
            "54000 55000 55P03 57014 57P01 58P01 P0001 XX000".split())
phase = version = state = "unknown"
with open(sys.argv[2], errors="replace") as log:
    for raw in log:
        line = raw.rstrip("\r\n")
        if line.startswith("{"):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("_tag") != "Error":
                continue
            error = event.get("error")
            message = error.get("message") if isinstance(error, dict) else None
            if not isinstance(message, str):
                break
            line = message.partition("\n")[0]
            match = re.search(r"\(SQLSTATE ([0-9A-Z]{5})\)\)*$", line)
            if match and match[1] in codes:
                state = match[1]
            break
        if line.startswith("ERROR:"):
            match = re.search(r" \(SQLSTATE ([0-9A-Z]{5})\)$", line)
            if match and match[1] in codes:
                state = match[1]
            break  # Following lines can contain arbitrary SQL and server detail.
        if line in phases:
            phase, version = phases[line], "unknown"
        elif line.startswith("Applying migration "):
            phase, version = "migration", versions.get(line, "unknown")
        elif line.startswith("Seeding data from "):
            phase, version = "seed", "unknown"
print(f"Migration evidence: last_phase={phase} last_source_version={version} sqlstate={state}")
PY
  (check_ledger supabase/migrations partial) 2>/dev/null || echo 'Partial ledger evidence unavailable'
  exit "$rc"
}
echo 'Applying repository migrations to local database'
"$cli" db reset --local >"$d/migrate.log" 2>&1 || migration_failure prefix "$?"
check_ledger supabase/migrations
active="$d/supabase/migrations/20260531000400_activate_billing_core.sql"
legacy="$d/supabase/migrations/legacy/20260318000003_phase16_billing.sql"
test "$(git hash-object "$active")" = 17e354cffb19863bc4057bfb7746b6ceea265d8e
test "$(git hash-object "$legacy")" = 8a9cca4b77e7445fa5f0c9e9b70d8f5c3494f551
sql=(docker exec -i supabase_db_stack psql -Xqw -h /var/run/postgresql -U postgres -d postgres -v ON_ERROR_STOP=1)
if ! python - "$active" "$legacy" >"$d/billing-prelude.sql" <<'PY'; then
from pathlib import Path
import re
import sys

active, legacy = (Path(p).read_bytes() for p in sys.argv[1:])
ddl = []
for table, size in [(b"billing_plans", 490), (b"org_billing", 525)]:
    pattern = rb"^CREATE TABLE IF NOT EXISTS public\." + table + rb" \([^;]+?^\);"
    statements = re.findall(pattern, active, re.M)
    if len(statements) != 1 or len(statements[0]) != size or re.findall(pattern, legacy, re.M) != statements:
        sys.exit("Billing definition mismatch")
    ddl.extend(statements)
print("""DO $$ BEGIN
  IF to_regclass('public.organizations') IS NULL OR to_regclass('public.billing_plans') IS NOT NULL
     OR to_regclass('public.org_billing') IS NOT NULL THEN
    RAISE EXCEPTION 'Unexpected billing boundary';
  END IF;
END $$;""")
for statement in ddl:
    print(statement.decode("ascii"))
print("""ALTER TABLE public.billing_plans ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.org_billing ENABLE ROW LEVEL SECURITY;
REVOKE TRUNCATE ON public.billing_plans, public.org_billing FROM PUBLIC, anon, authenticated;
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_policies WHERE schemaname='public' AND tablename IN ('billing_plans','org_billing'))
     OR EXISTS (SELECT FROM pg_roles WHERE rolname IN ('anon','authenticated') AND (rolsuper OR rolbypassrls))
     OR EXISTS (SELECT FROM pg_roles r CROSS JOIN (VALUES ('public.billing_plans'),('public.org_billing')) t(n)
                WHERE r.rolname IN ('anon','authenticated') AND has_table_privilege(r.oid,t.n,'TRUNCATE'))
  THEN RAISE EXCEPTION 'Unexpected initial billing access'; END IF;
END $$;""")
PY
  echo 'Billing prerequisite extraction failed'
  exit 1
fi
if ! "${sql[@]}" --single-transaction -f - <"$d/billing-prelude.sql" >/dev/null 2>&1; then
  echo 'Billing prerequisite transaction failed'
  exit 1
fi
# The repository ledger cannot bootstrap an empty database in file order: four
# migrations depend on an object that production already had (a table created
# by a later migration, a seeded organization, or an unrecorded column). The
# migrations themselves stay byte-identical; at each boundary only this
# disposable database receives the prerequisite, then replay resumes. The same
# boundaries are named for production-history replay in
# scripts/migration_recovery/candidate.py.
boundary_prelude() {
  python - "$d/supabase/migrations" "$1" <<'PY'
from pathlib import Path
import re
import subprocess
import sys

root, boundary = Path(sys.argv[1]), sys.argv[2]
absent = "DO $$ BEGIN IF {} THEN RAISE EXCEPTION 'Unexpected {} boundary'; END IF; END $$;"
# boundary: (later migration, pinned blob, table, statement length)
later = {
    "20260703170000": ("20260708150000_notifications.sql",
                       "8eadebadd803ac96ebb964d9541da1ef92a85498", "notifications", 529),
    "20260705050000": ("20260709200000_extended_intelligence_engine.sql",
                       "c71881435d3781c709505173e8d07c297658ee50", "organization_process_inventory", 452),
    "20260811175745": ("20260811180000_platform_knowledge_fabric.sql",
                       "60512dd4776ffd19d5eeaf2def29008800f60b63", "knowledge_sources", 1396),
}
if boundary in later:
    name, blob, table, size = later[boundary]
    path = root / name
    if subprocess.run(["git", "hash-object", str(path)], capture_output=True, text=True,
                      check=True).stdout.strip() != blob:
        sys.exit("Prerequisite source changed")
    pattern = rb"^CREATE TABLE IF NOT EXISTS public\." + table.encode() + rb" \([^;]+?^\);"
    statements = re.findall(pattern, path.read_bytes(), re.M)
    if len(statements) != 1 or len(statements[0]) != size:
        sys.exit("Prerequisite definition mismatch")
    print(absent.format(f"to_regclass('public.{table}') IS NOT NULL", table))
    print(statements[0].decode("ascii"))
    # The later migration enables RLS too; never leave the table open meanwhile.
    print(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;")
elif boundary == "20260719180000":
    # The migration seeds an allowlist row for a production smoke organization.
    org = "f07e57c0-1501-4000-8000-c04e57a00001"
    print(absent.format("to_regclass('public.test_credential_org_allowlist') IS NOT NULL OR "
                        f"EXISTS (SELECT FROM public.organizations WHERE id='{org}'::uuid)", "test-org"))
    print(f"INSERT INTO public.organizations (id, name) "
          f"VALUES ('{org}'::uuid, 'disposable qualification precondition');")
elif boundary == "20260805221000":
    # Production column absent from every recorded CREATE; this migration indexes it.
    print(absent.format("EXISTS (SELECT FROM information_schema.columns WHERE table_schema='public' "
                        "AND table_name='runs' AND column_name='triggered_by')", "runs"))
    print("ALTER TABLE public.runs ADD COLUMN IF NOT EXISTS triggered_by uuid;")
else:
    sys.exit("Unknown boundary")
PY
}
for boundary in 20260703170000 20260705050000 20260719180000 20260805221000 20260811175745; do
  for source in "${sources[@]}"; do
    name=${source##*/}
    if [[ ${name%%_*} < $boundary && ! -e supabase/migrations/$name ]]; then
      cp -- "$source" "supabase/migrations/$name"
    fi
  done
  "$cli" migration up --local >"$d/migrate.log" 2>&1 || migration_failure "resume-$boundary" "$?"
  if ! boundary_prelude "$boundary" >"$d/prelude.sql" ||
      ! "${sql[@]}" --single-transaction -f - <"$d/prelude.sql" >/dev/null 2>&1; then
    echo "Bootstrap prerequisite failed: boundary=$boundary"
    exit 1
  fi
  echo "Bootstrap prerequisite applied: boundary=$boundary"
done
cp -- "${sources[@]}" supabase/migrations/
staged=(supabase/migrations/*.sql)
(( ${#staged[@]} == ${#sources[@]} ))
for source in "${sources[@]}"; do
  cmp -s -- "$source" "supabase/migrations/${source##*/}"
done
"$cli" migration up --local >"$d/migrate.log" 2>&1 || migration_failure resume "$?"
echo 'Local pending migration replay completed'
check_ledger "$d/supabase/migrations"
if ! "${sql[@]}" -f - >/dev/null 2>&1 <<'SQL'; then
BEGIN READ ONLY;
DO $$ DECLARE n text; pol record; BEGIN
  FOREACH n IN ARRAY ARRAY['billing_plans','org_billing'] LOOP
    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid=('public.'||n)::regclass)
       OR (SELECT count(*) FROM pg_policies WHERE schemaname='public' AND tablename=n) <> 1
       OR NOT has_table_privilege('authenticated','public.'||n,'SELECT')
       OR NOT has_table_privilege('service_role','public.'||n,'SELECT')
       OR NOT has_table_privilege('service_role','public.'||n,'INSERT')
       OR has_table_privilege('anon','public.'||n,'TRUNCATE')
       OR has_table_privilege('authenticated','public.'||n,'TRUNCATE')
    THEN RAISE EXCEPTION 'Unexpected final billing access'; END IF;
    SELECT * INTO STRICT pol FROM pg_policies WHERE schemaname='public' AND tablename=n;
    IF pol.cmd <> 'SELECT' OR pol.roles <> ARRAY['public']::name[] OR pol.permissive <> 'PERMISSIVE'
       OR (n='billing_plans' AND (pol.policyname <> 'billing_plans_public_read' OR pol.qual <> 'true'))
       OR (n='org_billing' AND (pol.policyname <> 'org_billing_tenant_isolation' OR
           regexp_replace(pol.qual,'[[:space:]()]','','g') <>
           'org_idINSELECTom.org_idFROMorganization_membersomWHEREom.user_id=auth.uid'))
    THEN RAISE EXCEPTION 'Unexpected final billing policy'; END IF;
  END LOOP;
  FOREACH n IN ARRAY ARRAY['notifications','organization_process_inventory','knowledge_sources'] LOOP
    IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid=('public.'||n)::regclass)
       OR NOT EXISTS (SELECT FROM pg_policies WHERE schemaname='public' AND tablename=n)
    THEN RAISE EXCEPTION 'Unexpected final prerequisite access'; END IF;
  END LOOP;
END $$;
COMMIT;
SQL
  echo 'Final billing and prerequisite access verification failed'
  exit 1
fi
# M1 requires the complete byte-identical migration inventory and final
# prerequisite access checks, not customer data, sign-in or provider calls.
# The existing EXIT trap stops the disposable stack in this mode.
if [[ ${M1_MIGRATION_ONLY:-} == 1 ]]; then
  echo "M1 isolated migration replay: PASS (all tracked migrations and final prerequisite access)"
  exit 0
fi
install -d -m 700 "$d/config"
"$cli" status -o env 2>/dev/null | python -c 'import json,sys; keys={"DB_URL","API_URL","SERVICE_ROLE_KEY","ANON_KEY","JWT_SECRET"}; vals=dict(s.strip().split("=",1) for s in sys.stdin if "=" in s); print(json.dumps({k:vals[k].strip(chr(34)) for k in keys}))' > "$d/config/local.json"
chmod 600 "$d/config/local.json"
# scripts/ci/msp-browser-journey.sh reuses this verified bootstrap and runs its own
# fixture; it takes over the stack and stops it itself.
if [[ ${MSP_BOOTSTRAP_ONLY:-} == 1 ]]; then
  printf '%s\n' "$d" >"${MSP_BOOTSTRAP_STATE:?}"
  trap - EXIT
  echo 'Bootstrap verified; disposable stack handed to the caller'
  exit 0
fi
# PostgreSQL server binaries for the focused transactional controls (tests/db/*_pg.py).
# The tests start their own private cluster on a unix socket only. Never start or
# create a package-managed cluster: use preinstalled binaries when present, and
# otherwise install with service starts refused and no main cluster created.
if compgen -G '/usr/lib/postgresql/*/bin/initdb' >/dev/null; then
  pg_source=preinstalled
else
  pg_source=installed
  printf '#!/bin/sh\nexit 101\n' | sudo tee /usr/sbin/policy-rc.d >/dev/null
  sudo chmod 755 /usr/sbin/policy-rc.d
  sudo install -d /etc/postgresql-common/createcluster.d
  echo 'create_main_cluster = false' | sudo tee /etc/postgresql-common/createcluster.d/msp-no-main.conf >/dev/null
  sudo apt-get update -y -q >/dev/null
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q postgresql postgresql-client >/dev/null
  sudo rm -f /usr/sbin/policy-rc.d
fi
pg_bin=$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)
test -x "$pg_bin/initdb"
online=0
if command -v pg_lsclusters >/dev/null; then
  online=$(pg_lsclusters --no-header 2>/dev/null | awk '$4 ~ /^online/' | wc -l)
fi
echo "PostgreSQL binaries: $pg_source $pg_bin; package-managed clusters online: $online"
(( online == 0 ))
sudo useradd --system --no-create-home --shell /usr/sbin/nologin mspfixture
uid=$(id -u mspfixture)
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
seed_rc=0
# Run the original isolated SQL, REST and live delegation authorization tests
# using this same verified disposable stack. No second cluster or Docker access
# is required by these application tests.
qualification_tests=(
  tests/integration/test_msp_owner_create.py
  tests/integration/test_workspace_creation_registered.py
  tests/integration/test_voice_assignment_registered.py
  tests/db/test_atomic_workspace_creation_pg.py
  tests/integration/test_msp_database_security.py
  tests/integration/test_msp_rest_isolation.py
  tests/integration/test_msp_live_acceptance.py
  tests/integration/test_msp_local_config.py
)
offline_env=(env -i PATH=/usr/bin:/bin HOME="$d/config" MSP_LOCAL_CONFIG="$d/config/local.json"
  GRAVITRE_PG_BIN="$pg_bin" PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1)
sudo -u mspfixture "${offline_env[@]}" "$d/venv/bin/python" \
  tests/integration/seed_msp_test_organizations.py >"$d/seed.log" 2>&1 || seed_rc=$?
if (( seed_rc == 0 )); then
  sudo -u mspfixture "${offline_env[@]}" "$d/venv/bin/python" \
    -m pytest --noconftest -p no:cacheprovider -p tests.integration.msp_qualification_nodeids --tb=short -q -rfEs \
    --junitxml="$d/config/junit.xml" "${qualification_tests[@]}" >"$d/test.log" 2>&1 || rc=$?
else
  echo "Disposable organization seeding failed (exit $seed_rc); no acceptance result"
  # Emit only bounded, safe classifications. Never dump raw database logs.
  grep -E '^MSP seed failure: (sqlstate ([A-Z0-9]{5}|UNKNOWN)|invalid-disposable-config|ambiguous-fixture)$' "$d/seed.log" | head -1 || true
fi
denied4=$(sudo iptables -L MSPFIXTURE -vxn | awk '$3=="REJECT" {seen++; attempts+=$1} END {if (seen!=1) exit 1; print attempts+0}')
denied6=$(sudo ip6tables -L MSPFIXTURE -vxn | awk '$3=="REJECT" {seen++; attempts+=$1} END {if (seen!=1) exit 1; print attempts+0}')
echo "denied packets: IPv4=$denied4 IPv6=$denied6"
# Preserve only test identities and outcomes, never assertion bodies, logs,
# local credentials, JWTs, or provider data. Any absent or nonpassing case,
# missing module, failed process or network denial rejects qualification.
python3 - "$source_commit" "$source_tree" "$migration_tree" "$tracked" "$seed_rc" "$rc" \
  "$denied4" "$denied6" "$d/config/junit.xml" "${MSP_QUALIFICATION_EVIDENCE:-}" "${qualification_tests[@]}" <<'PYCODE'
import json, re, subprocess, sys, xml.etree.ElementTree as ET
from pathlib import Path

commit, tree, migration_tree, tracked, seed_rc, rc, denied4, denied6, junit, output, *files = sys.argv[1:]
modules = {f[:-3].replace("/", "."): f for f in files}
counts = {f: [0, 0] for f in files}
cases = []
seen_ids = set()
unrecognized = False
# The test directory is readable only by mspfixture; read it through sudo.
result = subprocess.run(["sudo", "cat", junit], capture_output=True)
if result.returncode == 0:
    for case in ET.fromstring(result.stdout).iter("testcase"):
        cls, name = case.get("classname", ""), case.get("name", "")
        f = next((f for m, f in modules.items() if cls == m or cls.startswith(m + ".")), None)
        if f is None:
            unrecognized = True
            continue
        state = next((t for t in ("failure", "error", "skipped") if case.find(t) is not None), "passed")
        if f == "tests/integration/test_voice_assignment_registered.py" and state != "passed":
            for prop in case.findall("properties/property"):
                value = prop.get("value", "")
                if prop.get("name") == "assignment_stage" and value in {"setup","stage","approve","create","verify","replay"}:
                    print(f"Assignment checkpoint: {value}")
                if prop.get("name") == "assignment_db_code" and re.fullmatch(r"(?:PGRST[0-9]{3}|[0-9][0-9A-Z]{4})", value):
                    print(f"Assignment database code: {value}")
            issue = case.find(state)
            frames = re.findall(r"test_voice_assignment_registered\.py:([0-9]{1,4}):", issue.text or "") if issue is not None else []
            if frames:
                print(f"Assignment fixture line: {frames[-1]}")
        ids = [p.get("value", "") for p in case.findall("properties/property[@name='m1_nodeid_sha256']")]
        if len(ids) != 1 or not re.fullmatch(r"[0-9a-f]{64}", ids[0]) or ids[0] in seen_ids:
            unrecognized = True
        else:
            seen_ids.add(ids[0])
        counts[f][state != "passed"] += 1
        cases.append({"file": f, "name": name, "status": state, "case_id": ids[0] if len(ids) == 1 else None})
else:
    print("No disposable qualification JUnit result")
for f, (ok, bad) in counts.items():
    print(f"{f}: {ok} passed, {bad} not passed")
passed = (int(seed_rc) == int(rc) == int(denied4) == int(denied6) == 0
          and not unrecognized and all(ok and not bad for ok, bad in counts.values()))
if output:
    Path(output).write_text(json.dumps({
        "candidate": commit, "tree": tree, "migration_tree": migration_tree,
        "migration_count": int(tracked), "seed_exit": int(seed_rc),
        "pytest_exit": int(rc) if int(seed_rc) == 0 else None,
        "denied_ipv4_packets": int(denied4), "denied_ipv6_packets": int(denied6),
        "passed": passed, "unexpected_tests": unrecognized, "cases": cases,
        "per_file": {f: {"passed": ok, "nonpassing": bad} for f, (ok, bad) in counts.items()},
    }, indent=2) + "\n")
sys.exit(0 if passed else 1)
PYCODE
echo 'MSP owner/create, registered workspace creation, transactional, SQL, REST and delegation controls passed; zero nonlocal application packets.'
