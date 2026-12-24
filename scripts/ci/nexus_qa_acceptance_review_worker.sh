#!/bin/bash
set -euo pipefail
root=$1
py=$2
identity=$3
private=$4
session=$5
reviewer=$6
operator=$7
custodian=$8
workspace=$9
ip link set lo up
cd "$root/backend"
exec sudo -u nexuscheck -- env -i HOME=/home/nexuscheck PATH="/usr/sbin:/usr/bin:/sbin:/bin"   PYTHONPATH=".:$root/scripts/ci:$root/scripts/ci/nexus_qa_reviewer" APP_ENV=test   GRAVITRE_PG_BIN=/usr/lib/postgresql/16/bin PYTHONDONTWRITEBYTECODE=1   SUPABASE_URL=http://127.0.0.1:54321 SUPABASE_ANON_KEY=fixture-anon   SUPABASE_SERVICE_ROLE_KEY=fixture-service SUPABASE_JWT_SECRET=fixture-jwt OPENAI_API_KEY=fixture-disabled   NEXUS_COMBINED=1 NEXUS_SUBJECT="$reviewer" NEXUS_WORKSPACE="$workspace"   NEXUS_SOCKET="$identity" NEXUS_WITNESS_DIRECTORY="$private" NEXUS_REVIEW_SESSION="$session"   NEXUS_OPERATOR_SUBJECT="$operator" NEXUS_CUSTODIAN_SUBJECT="$custodian"   "$py" -B -m pytest -p tests.conftest -p no:cacheprovider -q -rs --tb=no --show-capture=no   --junitxml="$private/case.xml" "$root/scripts/ci/manual_native_rehearsal_checks.py"
