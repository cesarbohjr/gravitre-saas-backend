"""Bounded SDK case evidence for AUTO-3 review. Never assign oracle verdicts."""
import json
import os
from pathlib import Path
import sys
from xml.etree import ElementTree


CASES = frozenset({
    *(f"tests.db.test_sdk_sla_rescue_pg.test_signed_sdk_sla_rescue[{decision}]"
      for decision in ("approved", "rejected", "tampered", "wrong_record")),
    *(f"tests.db.test_sdk_definition_plan_and_gate_pg.test_definition_only_connector_is_planned_then_gated_in_run[{decision}]"
      for decision in ("approved", "rejected", "tampered", "changed_properties")),
    "tests.db.test_installed_sla_rescue_pg.test_installed_sla_rescue[signed_trigger]",
})


def expected(candidate, tree, identity):
    return {"schema": 1, "candidate": candidate, "tree": tree, **identity,
            "cases": {name: "passed" for name in sorted(CASES)}}


def reduce_cases(root, candidate, tree, identity):
    rows = list(root.iter("testcase"))
    names = {f"{row.get('classname')}.{row.get('name')}" for row in rows}
    if (len(rows) != len(CASES) or names != CASES
            or any(node.tag in {"failure", "error", "skipped"} for node in root.iter())):
        raise ValueError("incomplete or unsuccessful connector case inventory")
    return expected(candidate, tree, identity)


def read_verified(path, candidate, tree, identity):
    if identity is None:
        return None
    try:
        data = json.loads(path.read_text())
        if (isinstance(data, dict) and type(data.get("schema")) is int
                and type(data.get("attempt")) is int and data == expected(candidate, tree, identity)):
            return data
    except (OSError, ValueError):
        pass
    return None


if __name__ == "__main__":
    # The runner already verified both Git objects and the pytest exit status.
    report = reduce_cases(ElementTree.parse(Path(sys.argv[1])).getroot(),
                          os.environ["M1_CANDIDATE"], os.environ["M1_TREE"],
                          {"run_id": os.environ["GITHUB_RUN_ID"], "attempt": int(os.environ["GITHUB_RUN_ATTEMPT"])})
    print(json.dumps(report, sort_keys=True))
