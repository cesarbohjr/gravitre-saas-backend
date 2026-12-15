#!/usr/bin/env bash
set -euo pipefail
test "${RUNNER_ENVIRONMENT:?}" = github-hosted
test "${GITHUB_REF:?}" = refs/heads/qualification/m1-registered-evidence-20261213
test "$(git -C candidate rev-parse HEAD)" = "${NEXUS_PRODUCT:?}"
test "$(git -C candidate rev-parse HEAD^{tree})" = "${NEXUS_TREE:?}"
test -x "$(pg_config --bindir)/initdb"
test -x "$(pg_config --bindir)/pg_ctl"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
python -m venv "$scratch/venv"
"$scratch/venv/bin/python" -m pip install --quiet --disable-pip-version-check     -r candidate/backend/requirements.txt 'psycopg[binary]==3.2.9' 'pytest==8.4.2'
mkdir -p nexus-causal-evidence
rc=0
backend="$PWD/candidate/backend"
# Local Unix-socket PostgreSQL only. Inherit neither credentials nor provider configuration.
(cd "$backend" && sudo unshare --net -- runuser -u "$(id -un)" -- env -i     "PATH=$scratch/venv/bin:/usr/bin:/bin" "HOME=$scratch" "GRAVITRE_PG_BIN=$(pg_config --bindir)"     "PYTHONPATH=$backend" PYTEST_DISABLE_PLUGIN_AUTOLOAD=1     "$scratch/venv/bin/python" -m pytest -o addopts= -q --junitxml="$scratch/private.xml"     'tests/db/test_goal_environment_handoff_pg.py::test_original_uuid_survives_only_in_its_original_workspace[observed]' \
    'tests/db/test_goal_environment_handoff_pg.py::test_original_uuid_survives_only_in_its_original_workspace[unmapped_attestor]' \
    'tests/db/test_goal_environment_handoff_pg.py::test_original_uuid_survives_only_in_its_original_workspace[different_recommendation]' \
    >"$scratch/private.log" 2>&1) || rc=$?
python - "$scratch/private.xml" "$NEXUS_PRODUCT" "$NEXUS_TREE" "$rc" > nexus-causal-evidence/result.json <<'PY'
import json, sys, xml.etree.ElementTree as ET
from pathlib import Path
path, checkout, tree, exit_code = sys.argv[1:]
expected=["test_original_uuid_survives_only_in_its_original_workspace[observed]","test_original_uuid_survives_only_in_its_original_workspace[unmapped_attestor]","test_original_uuid_survives_only_in_its_original_workspace[different_recommendation]"]
results = {}
for node in ET.parse(path).iter("testcase") if Path(path).is_file() else ():
    name = node.attrib.get("name")
    if name in expected and name not in results:
        results[name] = "failed" if node.find("failure") is not None else (
            "error" if node.find("error") is not None else "skipped" if node.find("skipped") is not None else "passed")
    elif name in results:
        results[name] = "duplicate"
passed = int(exit_code) == 0 and len(results) == len(expected) and all(results.get(x) == "passed" for x in expected)
print(json.dumps({"checkout":checkout,"tree":tree,"result":{x:results.get(x,"not_run") for x in expected},
                  "passed":passed,"m1_certified":False,"proof_scope":"synthetic sign-in dependency and moderated model fixture; real scoped database RPC",
                  "live_provider":False,"signed_in_customer_journey":False,"runner_exit":int(exit_code)}))
sys.exit(0 if passed else 1)
PY
