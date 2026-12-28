"""journey.py offboarding: an owner deletes a workspace that did real work, in a database with every migration applied.

What must be left is who did what, for 90 days. Then a backup from before the deletion is restored beside it, and the
deletion is carried out again there. Another workspace must be exactly as it was, and still work.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import __main__ as j
import psycopg

DB = "supabase_db_stack"
KEPT_WITHOUT_CONTENT = {"source_purge_receipts", "memory_cache_generations", "memory_cache_erasure_obligations", "domain_event_outbox", "msp_delegation_audit"}
PARTNERS = {"audit_events", "audit_logs"}  # Checked row by row in only_partners.
MAY_REMAIN = {"deleted_workspaces", "deleted_workspace_audit"} | KEPT_WITHOUT_CONTENT
ONLY_IN_ITS_OWN_DATABASE = ("plpgsql", "pg_cron", "pg_net", "supabase_vault", "pgsodium")


def inside(*command: str, stdin: bytes | None = None, check: bool = True) -> str:
    done = subprocess.run(["docker", "exec", "-i", DB, *command], input=stdin, capture_output=True)
    if check and done.returncode:
        raise SystemExit(f"FIRST_BREAK: {command[0]} -> {done.returncode} {done.stderr.decode()[-1500:]}")
    return done.stdout.decode()


def sql(text: str, database: str = "postgres") -> str:
    return inside("psql", "-U", "supabase_admin", "-d", database, "-XqAt", "-v", "ON_ERROR_STOP=1", stdin=text.encode()).strip()


def tables_holding(values: list[str], database: str = "postgres") -> dict[str, int]:
    """Every table in the product's schema with a row that contains any of these, however it is stored."""
    found: dict[str, int] = {}
    table = None
    for line in inside("pg_dump", "-U", "supabase_admin", "-d", database, "--data-only", "-n", "public").splitlines():
        if line.startswith("COPY public."):
            table = line.split()[1].removeprefix("public.").strip('"')
        elif line == "\\.":
            table = None
        elif table and any(value in line for value in values):
            found[table] = found.get(table, 0) + 1
    return found


def counted(database: str = "postgres") -> dict[str, int]:
    names = sql("SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r' ORDER BY 1", database).split()
    return {n: int(c) for n, c in (line.split("|") for line in sql(
        " UNION ALL ".join(f"SELECT '{n}', count(*) FROM public.\"{n}\"" for n in names), database).splitlines())}


def partners_entries(values: list[str], database: str = "postgres") -> dict[str, list]:
    """Audit entries that name the deleted workspace. The partner that managed it keeps its own record of linking it, by ID."""
    like = " OR ".join(f"a::text LIKE '%{value}%'" for value in values)
    return {t: json.loads(sql(f"SELECT coalesce(json_agg(json_build_array(org_id, action) ORDER BY action), '[]') FROM public.{t} a WHERE {like}", database))
            for t in ("audit_events", "audit_logs")}


def finish(case: dict) -> str:
    j.reset_ticket()
    j.call("POST", f"/api/goals/objectives/{case['goal']}/execute", case["requester"], org=case["org"], body={"revisionId": case["revision"]})
    run = j.runs_of(case)[0]["run_id"]
    j.call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=case["org"], body={})
    ended = j.until("the run to finish", 120, lambda: next((r for r in j.runs_of(case) if r["status"] in j.STOPPED), None))
    assert ended["status"] == "completed", ended
    return run


def offboarding() -> None:
    result = j.EVIDENCE["offboarding"] = {"label": "One disposable database on one CI machine. Not a recovery-time result."}
    missed: list[str] = []

    def check(name: str, passed: bool, detail=None) -> None:  # One miss doesn't hide what comes after it.
        try:
            j.check(name, passed, detail)
        except SystemExit:
            missed.append(name)

    def only_partners(database: str = "postgres") -> bool:
        """The two entries of linking it, each in both audit tables, all in the partner's own workspace."""
        return all(entries == [[partner, "msp.client.approved"], [partner, "msp.client.link_requested"]]
                   for entries in partners_entries([org, run, gone["goal"]], database).values())
    other = j.saved_goal()
    finish(other)
    # What work like this leaves in every table. The one to be deleted says the same words, so they must come back to this.
    ticket = json.loads((Path(__file__).parents[3] / "backend/tests/services/fixtures/freshservice/ticket_view.json").read_text())["ticket"]["subject"]
    words = [j.STATEMENT, ticket]
    result["words_before"] = tables_holding(words)
    j.reset_ticket()  # The other workspace resolved it, and a Goal is only planned for a ticket that is still open.
    gone = j.saved_goal()
    owner, org = gone["requester"], gone["org"]
    second = j.call("POST", "/api/organizations", owner, body={"name": "Second workspace"}, headers={"Idempotency-Key": str(j.uuid4())}).json()
    second = (second.get("organization") or second)["id"]
    run = finish(gone)
    partner = j.rows("SELECT msp_org_id::text AS id FROM msp_clients WHERE client_org_id = %s", org)[0]["id"]
    # Someone with no other workspace, and a name nothing else has. In this throwaway database only.
    named = ["Secret client merger", "only-here@example.test"]
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        db.execute("UPDATE organizations SET name = %s WHERE id = %s", (named[0], org))
        db.execute("INSERT INTO workspace_creation_requests (actor_user_id, request_key, name, slug, org_id) VALUES (%s, %s, %s, 'merger', %s)", (owner["id"], str(j.uuid4()), named[0], org))
        db.execute("INSERT INTO users (org_id, email, full_name) VALUES (%s, %s, 'Only Here')", (org, named[1]))
    result["held_before"] = tables_holding([org, run, gone["goal"]])
    check("the_workspace_had_real_work_in_it", len(result["held_before"]) >= 20 and {"workflow_runs", "audit_events"} <= set(result["held_before"]), result["held_before"])
    others = lambda database="postgres": tables_holding([other["org"]], database)  # noqa: E731
    path = f"/api/organizations/{org}"

    refused = {who: j.call("DELETE", path, person, org=org, ok=None).status_code for who, person in (
        ("another workspace's owner", other["requester"]), ("its reviewer, not an owner", gone["reviewer"]))}
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:  # In this throwaway database only: an operator places holds in SQL.
        db.execute("INSERT INTO org_legal_holds (org_id, reason) VALUES (%s, 'rehearsal')", (org,))
    held = j.call("DELETE", path, owner, org=org, ok=None)
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        db.execute("UPDATE org_legal_holds SET released_at = now() WHERE org_id = %s", (org,))
    result["refused"] = {**refused, "under a legal hold": [held.status_code, held.text[:200]]}
    check("only_its_owner_can_delete_it_and_not_under_a_legal_hold", all(s in (403, 404) for s in refused.values())
            and held.status_code == 409 and "legal hold" in held.text and tables_holding([org]).get("organizations") == 1, result["refused"])

    began = time.time()
    inside("pg_dump", "-U", "supabase_admin", "-d", "postgres", "-Fc", "-n", "public", "-n", "auth", "-f", "/tmp/before.dump")
    result["backup_s"], before = time.time() - began, counted()
    # The API's own daily and recovery jobs may touch the other workspace too, so its settled state is compared.
    result["other_before"] = others()
    began = time.time()
    deleted = j.call("DELETE", path, owner, org=org, ok=None)
    result["deletion"] = {"status": deleted.status_code, "body": deleted.text[:600], "took_s": time.time() - began}
    check("its_owner_deleted_it", deleted.status_code == 200, result["deletion"])

    result["held_after"] = tables_holding([org, run, gone["goal"]])
    result["partners_own_entries"] = partners_entries([org, run, gone["goal"]])
    check("nothing_of_it_is_left_but_who_did_what", set(result["held_after"]) <= MAY_REMAIN | PARTNERS and only_partners()
            and {"deleted_workspaces", "deleted_workspace_audit"} <= set(result["held_after"]), result["held_after"])
    def words_left(database: str = "postgres") -> dict:
        extra = {t: n - result["words_before"].get(t, 0) for t, n in tables_holding(words, database).items() if n > result["words_before"].get(t, 0)}
        return {"names": tables_holding(named, database), "words": extra}
    result["words_left"], had = words_left(), len(result["words_before"])
    check("no_name_address_goal_or_ticket_text_of_it_is_left", had >= 2 and not any(result["words_left"].values()), [had, result["words_left"]])
    events = sql(f"SELECT string_agg(DISTINCT event_type, ',') FROM public.domain_event_outbox WHERE org_id = '{org}'")
    check("only_the_connected_app_clean_up_events_are_left", events in ("", "source.disconnected"), events)
    kept = json.loads(sql(f"""SELECT json_build_object('by', deleted_by, 'days', extract(day FROM expires_at - deleted_at),
        'entries', (SELECT count(*) FROM public.deleted_workspace_audit a WHERE a.org_id = d.org_id),
        'actions', (SELECT json_agg(DISTINCT action) FROM public.deleted_workspace_audit a WHERE a.org_id = d.org_id),
        'columns', (SELECT json_agg(attname ORDER BY attnum) FROM pg_attribute WHERE attrelid='public.deleted_workspace_audit'::regclass AND attnum > 0))
        FROM public.deleted_workspaces d WHERE org_id = '{org}'"""))
    result["kept"] = kept
    check("the_record_says_who_and_when_and_ends_after_90_days", kept["by"] == owner["id"] and kept["days"] == 90 and kept["entries"] >= 5
            and "workflow.execute.approved" in kept["actions"]
            and kept["columns"] == ["id", "org_id", "source", "action", "actor_id", "resource_type", "resource_id", "happened_at"], kept)

    # The people: the owner keeps their profile and their other workspace; nobody can reach the deleted one.
    asked = {name: j.call("GET", "/api/goals", who, org=to, ok=None).status_code for name, who, to in (
        ("owner, deleted workspace", owner, org), ("reviewer, deleted workspace", gone["reviewer"], org), ("owner, second workspace", owner, second))}
    profile = sql(f"SELECT org_id FROM public.users WHERE auth_user_id = '{owner['id']}'")
    result["people"] = {**asked, "owner_profile_moved_to_second": profile == second}
    check("its_owner_still_has_their_profile_and_other_workspace", profile == second and asked["owner, second workspace"] == 200, result["people"])
    check("nobody_is_let_into_the_deleted_workspace", [asked["owner, deleted workspace"], asked["reviewer, deleted workspace"]] == [403, 403], result["people"])
    result["other_after"] = others()
    lost = {t: [n, result["other_after"].get(t, 0)] for t, n in result["other_before"].items() if result["other_after"].get(t, 0) < n}
    works = j.call("GET", f"/api/goals/objectives/{other['goal']}/progress", other["requester"], org=other["org"], ok=None).status_code
    check("the_other_workspace_lost_nothing_and_works", not lost and works == 200, [lost, works])

    # A backup from before the deletion, restored beside the live database.
    listed = sql("SELECT json_agg(json_build_object('org_id', org_id, 'deleted_by', deleted_by, 'deleted_at', deleted_at)) FROM public.deleted_workspaces")
    began = time.time()
    sql("CREATE DATABASE restored TEMPLATE template0;")
    sql("DROP SCHEMA public CASCADE;", "restored")
    for line in sql("SELECT extname || ' ' || extnamespace::regnamespace FROM pg_extension ORDER BY oid").splitlines():
        name, schema = line.split()
        if name not in ONLY_IN_ITS_OWN_DATABASE:
            sql(f'CREATE SCHEMA IF NOT EXISTS "{schema}"; CREATE EXTENSION IF NOT EXISTS "{name}" SCHEMA "{schema}" CASCADE;', "restored")
    said = subprocess.run(["docker", "exec", DB, "pg_restore", "-U", "supabase_admin", "-d", "restored", "/tmp/before.dump"], capture_output=True)
    result["restore"] = {"took_s": time.time() - began, "errors": [e for e in said.stderr.decode().splitlines() if "error:" in e][:20]}
    after = counted("restored")
    differ = {t: [n, after.get(t)] for t, n in before.items() if after.get(t) != n}
    result["restore"].update(tables=len(before), rows=sum(before.values()), rows_restored=sum(after.values()), differ=differ)
    # The dump and the count are moments apart, and the API's jobs keep writing.
    check("the_backup_restored_and_did_hold_the_workspace", sum(abs((b or 0) - a) for a, b in differ.values()) <= 5
            and set(result["held_before"]) <= set(tables_holding([org, run, gone["goal"]], "restored")), result["restore"])
    replay = f"SET ROLE service_role; SELECT string_agg(outcome, ',') FROM public.replay_workspace_deletions('{listed}'::jsonb)"
    result["replayed"] = [sql(replay, "restored"), sql(replay, "restored")]
    result["held_in_the_restored_copy"] = tables_holding([org, run, gone["goal"]], "restored")
    date = f"SELECT deleted_at || ' ' || expires_at FROM public.deleted_workspaces WHERE org_id = '{org}'"
    check("the_restored_copy_does_not_bring_it_back", result["replayed"] == ["deleted again", "already gone"]
            and set(result["held_in_the_restored_copy"]) <= MAY_REMAIN | PARTNERS and only_partners("restored") and sql(date) == sql(date, "restored"),
            [result["replayed"], result["held_in_the_restored_copy"]])
    result["words_left_in_the_copy"] = words_left("restored")
    check("the_restored_copy_holds_none_of_its_words", not any(result["words_left_in_the_copy"].values()), result["words_left_in_the_copy"])
    left = others("restored")
    check("the_restored_copy_keeps_the_other_workspace", all(left.get(t, 0) >= n for t, n in result["other_before"].items() if t not in differ), [result["other_before"], left])

    # Its date comes, in this throwaway database only.
    expire = "SET ROLE service_role; SELECT public.expire_deleted_workspace_audit()"
    early = sql(expire)
    sql(f"UPDATE public.deleted_workspaces SET deleted_at = now() - interval '91 days', expires_at = now() - interval '91 days' + interval '90 days' WHERE org_id = '{org}'")
    result["expired"] = {"before_its_date": early, "after": sql(expire), "still_held": tables_holding([org])}
    check("the_record_ends_on_its_date", early == "0" and result["expired"]["after"] == "1"
            and set(result["expired"]["still_held"]) <= KEPT_WITHOUT_CONTENT | PARTNERS and only_partners(), result["expired"])
    assert not missed, missed
