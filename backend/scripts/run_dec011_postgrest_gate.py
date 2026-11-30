"""Mandatory DEC-011 gate with required concurrency and latency evidence."""
import json
import math
import os
from pathlib import Path
import tempfile
from unittest.mock import patch
from uuid import UUID

from run_dec008_postgrest_gate import run_gate


def validate_concurrency(report):
    if (report["finding"] != "DEC-011" or report["scope"] != "isolated_local_postgrest"
            or report["concurrent_writers"] != 4 or report["committed_mutations"] != 48
            or report["distinct_generations"] != 48 or report["tenant_isolation"] is not True
            or report["certifies_whole_finding"] is not False):
        raise ValueError("Invalid DEC-011 concurrency summary")
    seen = {report["initial_generation"]}
    rounds = report["rounds"]
    if len(rounds) != 12:
        raise ValueError("Expected twelve concurrent mutation rounds")
    for index, row in enumerate(rounds):
        tokens = row["committed_generations"]
        if (row["round"] != index or len(tokens) != 4 or len(set(tokens)) != 4
                or seen.intersection(tokens) or row["observed_generation"] not in tokens
                or row["other_tenant_unchanged"] is not True):
            raise ValueError("Invalid committed generation or tenant-isolation evidence")
        for token in tokens:
            UUID(token)
        seen.update(tokens)
    timings = report["authority_read_latency"]
    values = [timings[key] for key in ("p50_ms", "p95_ms", "p99_ms")]
    if (timings["samples"] != 100 or any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in values)
            or values != sorted(values)):
        raise ValueError("Missing or invalid DEC-011 latency measurements")


def main():
    output = Path("dec011-postgrest-evidence.json")
    with tempfile.TemporaryDirectory(prefix="dec011-concurrency-") as directory:
        detail = Path(directory) / "concurrency.json"
        with patch.dict(os.environ, {"DEC011_CONCURRENCY_EVIDENCE_PATH": str(detail)}):
            status = run_gate(
                finding="DEC-011", test_file="tests/test_dec011_department_memory_postgrest.py",
                count=9, output_name=str(output),
                expected_sha_env="DEC011_EXPECTED_SHA", strict_checkout=True,
                expected_pg_version=os.environ.get("DEC011_EXPECTED_PG_VERSION", "18.7"),
            )
        if status:
            return status
        evidence = json.loads(output.read_text())
        try:
            report = json.loads(detail.read_text())
            validate_concurrency(report)
            evidence["concurrency_and_latency"] = report
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            evidence.update(status="FAILED", failure_class=type(exc).__name__,
                            failure_reason="Missing or invalid concurrency/latency evidence")
            status = 1
        output.write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n")
        print(json.dumps(evidence, sort_keys=True))
        return status


if __name__ == "__main__":
    raise SystemExit(main())
