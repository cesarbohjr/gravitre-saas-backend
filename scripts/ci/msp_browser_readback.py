"""Independent PostgreSQL readback for the GVT-MSP-02 browser journey.

Runs after the browser has finished, in its own process and on its own
connection, and checks the durable state behind the create response the
browser captured. Prints only synthetic identifiers and booleans.
"""
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

import psycopg


def main() -> int:
    config = json.loads(Path(sys.argv[1]).read_text())
    evidence = json.loads(Path(sys.argv[2]).read_text())
    dsn = urlsplit(config["DB_URL"])
    if (dsn.hostname, dsn.port, dsn.path) != ("127.0.0.1", 54322, "/postgres"):
        sys.exit("Readback refuses a non-disposable database")
    created = evidence["create"]["body"]["client"]
    msp, owner, rival = evidence["msp_org_id"], evidence["owner_user_id"], evidence["rival_user_id"]
    client, relationship = created["client_org_id"], created["id"]
    with psycopg.connect(config["DB_URL"], autocommit=True) as db:
        db.execute("SET default_transaction_read_only = on")
        one = lambda sql, *args: db.execute(sql, args).fetchall()
        checks = {
            "msp_account_type": one("select account_type from organizations where id=%s", msp) == [("msp",)],
            "single_child_by_name": one("select id::text from organizations where name=%s",
                                        evidence["client_name"]) == [(client,)],
            "child_parent_is_msp": one("select parent_org_id::text from organizations where id=%s", client) == [(msp,)],
            "single_active_relationship": one(
                "select id::text, msp_org_id::text, status from msp_clients where client_org_id=%s",
                client) == [(relationship, msp, "active")],
            "owner_is_only_member": one("select user_id::text, role from organization_members where org_id=%s",
                                        client) == [(owner, "owner")],
            "billed_by_msp": one("select billing_source, billed_by_org_id::text from org_billing where org_id=%s",
                                 client) == [("msp", msp)],
            "rival_recovered_to_own_workspace": one(
                "select count(*) from organization_members where user_id=%s and org_id=%s",
                rival, evidence["rival"]["browser_recovered_org_id"]) == [(1,)],
            "rival_not_member": one(
                "select count(*) from organization_members where user_id=%s and org_id in (%s,%s)",
                rival, msp, client) == [(0,)],
        }
    print(json.dumps({"msp_org_id": msp, "client_org_id": client, "relationship_id": relationship,
                      "checks": checks}, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
