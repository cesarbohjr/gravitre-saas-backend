"""Mandatory ECO-013/DEC-005 conversation writer gate; separate from reader gates."""
import os

from run_dec008_postgrest_gate import run_gate


MODULE_COUNTS = {
    "tests.test_eco013_plan_authority_postgrest": 8,
    "tests.test_eco013_claim_update_postgrest": 4,
    "tests.test_eco013_sync_writer_postgrest": 1,
}


if __name__ == "__main__":
    raise SystemExit(run_gate(
        finding="ECO-013",
        test_file=tuple(module.replace(".", "/") + ".py" for module in MODULE_COUNTS),
        count=sum(MODULE_COUNTS.values()), expected_module_counts=MODULE_COUNTS,
        output_name="eco013-postgrest-evidence.json",
        expected_sha_env="ECO013_EXPECTED_SHA", strict_checkout=True,
        expected_pg_version=os.environ.get("ECO013_EXPECTED_PG_VERSION", "18.7"),
    ))
