#!/usr/bin/env bash
# Only the registered GitHub-hosted disposable CRM fixture may call this.
set -euo pipefail
umask 077
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/qualification/m1-registered-evidence-20261213
test "$(git rev-parse HEAD)" = "${GITHUB_SHA:?}"
test "$#" = 2
stack="$1"
scratch="$2"
[[ "$stack" =~ ^/tmp/msp-qualification\.[[:alnum:]]+$ ]]
[[ "$scratch" =~ ^/tmp/m1-signed-in\.[[:alnum:]]+$ ]]
test -f "$stack/config/local.json"
test -d "$scratch/home"
python scripts/ci/m1-isolated-evidence.py check-local "$stack/config/local.json"
# The pinned GitHub setup action exports a Unix socket, not the default context.
ctx=$(docker context show)
case "$ctx" in default|setup-docker-action) ;; *) exit 2 ;; esac
[[ "${DOCKER_HOST:-unix:///var/run/docker.sock}" =~ ^unix:///[^[:space:]]+$ ]]
[[ "$(docker inspect --format '{{.Name}} {{.State.Running}}' supabase_db_stack)" == "/supabase_db_stack true" ]]
dst="$scratch/home/nexus-attestor-password"
sudo -u m1fixture test ! -e "$dst"
secret=$(python -c 'import secrets; print(secrets.token_hex(32))')
[[ "$secret" =~ ^[0-9a-f]{64}$ ]]
trap 'unset secret' EXIT
{
    printf '%s\n' 'BEGIN;'
    printf "CREATE ROLE m1_fixture_nexus_attestor LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '%s';\n" "$secret"
    printf '%s\n' 'GRANT gravitre_model_attestor TO m1_fixture_nexus_attestor;' 'COMMIT;'
} | docker exec -i supabase_db_stack psql -Xqw -h /var/run/postgresql -U postgres -d postgres -v ON_ERROR_STOP=1     >"$scratch/private-attestor-setup.log" 2>&1
test "$(docker exec supabase_db_stack psql -XqAtw -h /var/run/postgresql -U postgres -d postgres -v ON_ERROR_STOP=1     -c "select pg_has_role('m1_fixture_nexus_attestor','gravitre_model_attestor','MEMBER')
       and not pg_has_role('m1_fixture_nexus_attestor','service_role','MEMBER')
       and not has_table_privilege('m1_fixture_nexus_attestor','public.model_calls','INSERT')")" = t
printf '%s\n' "$secret" | sudo -u m1fixture sh -c 'umask 077; cat >"$1"' _ "$dst"
test "$(sudo -u m1fixture stat -c '%a:%U' "$dst")" = 600:m1fixture
unset secret

