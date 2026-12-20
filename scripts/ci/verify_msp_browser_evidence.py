"""Bind this job's disposable browser response and separate SQL readback to its checkout."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from uuid import UUID


CHECKS = {
    "msp_account_type", "single_child_by_name", "child_parent_is_msp",
    "single_active_relationship", "owner_is_only_member", "billed_by_msp",
    "rival_recovered_to_own_workspace", "rival_not_member",
}


def verify(browser, sql):
    created = browser["create"]["body"]["client"]
    ids = {
        "msp_org_id": browser["msp_org_id"],
        "client_org_id": created["client_org_id"],
        "relationship_id": created["id"],
    }
    if browser["create"]["status"] != 201 or len({UUID(v) for v in ids.values()}) != 3:
        raise ValueError("Expected a new child and relationship")
    if any(sql[key] != value for key, value in ids.items()):
        raise ValueError("Browser and PostgreSQL identities differ")
    checks = sql["checks"]
    if checks.keys() != CHECKS or not all(value is True for value in checks.values()):
        raise ValueError("Incomplete or failed PostgreSQL readback")


def main():
    def rev(ref):
        return subprocess.check_output(["git", "rev-parse", ref], text=True).strip()

    sha = rev("HEAD")
    if sha != os.environ["GITHUB_SHA"] or os.environ["GITHUB_REF"] != "refs/heads/development":
        raise SystemExit("Unexpected MSP source")
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], check=True)
    root = Path("msp-browser-evidence")
    inputs = {name: (root / name).read_bytes() for name in ("evidence.json", "readback.json")}
    browser, sql = json.loads(inputs["evidence.json"]), json.loads(inputs["readback.json"])
    verify(browser, sql)

    # Negative controls only in memory. Never change either captured record.
    for bad in (
        {**sql, "msp_org_id": browser["rival_org_id"]},
        {**sql, "client_org_id": sql["msp_org_id"]},
        {**sql, "relationship_id": sql["client_org_id"]},
        {**sql, "checks": {}},
        {**sql, "checks": {**sql["checks"], "rival_not_member": False}},
    ):
        try:
            verify(browser, bad)
        except ValueError:
            continue
        raise SystemExit("An invalid evidence pair was accepted")

    manifest = {
        "commit": sha, "tree": rev("HEAD^{tree}"), "migrations": rev("HEAD:supabase/migrations"),
        "run": int(os.environ["GITHUB_RUN_ID"]), "attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
        "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in inputs.items()},
    }
    with (root / "source.json").open("x") as out:
        json.dump(manifest, out, indent=2)
    print("MSP browser and SQL matched, 8 checks passed, 5 invalid pairs rejected")
    print(json.dumps(manifest, sort_keys=True))


if __name__ == "__main__":
    main()
