#!/bin/bash
set -euo pipefail
root=$1
py=$2
socket=$3
token=$4
subject=$5
workspace=$6
home=$(getent passwd nexuscheck | cut -d: -f6)
ip link set lo up
cd "$root/backend"
echo NEXUS_STAGE:deps
sudo -u nexuscheck -- env -i HOME="$home" PATH="/usr/sbin:/usr/bin:/sbin:/bin" \
  PYTHONPATH=".:$root/scripts/ci/nexus_qa_reviewer" APP_ENV=test \
  GRAVITRE_PG_BIN=/usr/lib/postgresql/16/bin PYTHONDONTWRITEBYTECODE=1 \
  SUPABASE_URL=http://127.0.0.1:54321 SUPABASE_ANON_KEY=fixture-anon \
  SUPABASE_SERVICE_ROLE_KEY=fixture-service SUPABASE_JWT_SECRET=fixture-jwt OPENAI_API_KEY=fixture-disabled \
  NEXUS_COMBINED=1 NEXUS_SUBJECT="$subject" NEXUS_WORKSPACE="$workspace" \
  NEXUS_SOCKET="$socket" NEXUS_TOKEN_FILE="$token" \
  "$py" -m pytest -p tests.conftest -q -rs --tb=no --show-capture=no \
  --junitxml="$home/result.xml" "$root/scripts/ci/nexus_qa_hosted_checkpoints.py::test_hosted_acceptance_identity_crosses_both_native_checkpoints"
echo NEXUS_STAGE:runtime
"$py" - "$home/result.xml" <<'PY'
from sys import argv
from xml.etree import ElementTree as ET
case, = ET.parse(argv[1]).iter("testcase")
assert case.get("name") == "test_hosted_acceptance_identity_crosses_both_native_checkpoints"
assert all(case.find(key) is None for key in ("skipped","failure","error"))
PY
echo NEXUS_STAGE:passed
