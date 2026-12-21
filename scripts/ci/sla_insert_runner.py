"""Runner-only bridge to the disposable database container. No Docker or admin
access in pytest. The single bootstrap accepts only fixed typed pins, exits,
and cannot be requested again. Every trial opens a new restricted login.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import UUID

MARK = "SLA_SOCKET "
ADMIN = "supabase_admin"
LOGIN = "qa_sla_harness"


def socket_sql(user, query):
    assert user in (ADMIN, LOGIN)
    # Provision through the existing local admin socket. The fixture login
    # has no OS peer mapping. Use only the existing in-container IPv4 loopback
    # client path for it. No authentication edits, passwords or fallback.
    host = "/var/run/postgresql" if user == ADMIN else "127.0.0.1"
    proc = subprocess.run([
        "docker", "exec", "-i", "-e", "PGPASSFILE=/dev/null", "-e", "PGPASSWORD=",
        "supabase_db_stack", "psql", "-XqAtw", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose",
        "-h", host, "-p", "5432", "-U", user, "-d", "postgres",
    ], input=query, text=True, capture_output=True, timeout=30)
    if proc.returncode:
        # Never echo SQL, identifiers from the database, or a connection string.
        code = re.findall(r"(?:ERROR|FATAL):\s+([0-9A-Z]{5}):", proc.stderr)
        line = re.findall(r"at line (\d+)", proc.stderr)
        raise RuntimeError(("provision" if user == ADMIN else "restricted", proc.returncode,
                            code[-1:], line[-1:], "authentication failed" in proc.stderr,
                            "no password supplied" in proc.stderr))
    return proc.stdout.strip().splitlines()


def provision(pins):
    expected = {"org", "run", "actor", "workflow", "install", "play", "env"}
    assert set(pins) == expected | {"snapshot_digest", "payload_digest", "ingress"}
    for name in expected:
        assert str(UUID(pins[name])) == pins[name]
    assert pins["ingress"] == "threshold-1:" + pins["workflow"]
    for name in ("snapshot_digest", "payload_digest"):
        assert re.fullmatch("[a-f0-9]{64}", pins[name])
    template = Path(__file__).with_name("sla_insert_fixture.sql").read_text()
    for name, value in pins.items():
        template = template.replace("{" + name + "}", "'" + value + "'")
    # Fresh names only. All role creation and default ACL changes are atomic.
    prefix = """
BEGIN;
SET LOCAL statement_timeout = '15s';
DO $$
BEGIN
    IF session_user <> 'supabase_admin' OR current_user <> session_user
       OR inet_client_addr() IS NOT NULL OR current_database()<>'postgres'
       OR current_setting('server_version_num')::int/10000 <> 17
       OR (SELECT count(*) FROM supabase_migrations.schema_migrations) <> 369
       THEN RAISE SQLSTATE 'P7681'; END IF;
END $$;
"""
    assert socket_sql(ADMIN, prefix + template + "\nCOMMIT;\nSELECT 'provisioned';\n") == ["provisioned"]
    print("fence: isolated bootstrap exited, fixture-only membership and private ACL verified", flush=True)


def restricted(op, data):
    # The login has no inherited access. Test denials separately from SET ROLE.
    prefix = """BEGIN;
SET LOCAL statement_timeout = '12s';
SELECT session_user,current_user,inet_client_addr()='127.0.0.1'::inet
    AND inet_server_addr()='127.0.0.1'::inet AND current_database()='postgres',
    pg_has_role(session_user,'qa_caller','SET'),pg_has_role(session_user,'qa_insert','SET'),
    has_schema_privilege(session_user,'qa_step','USAGE');
"""
    expected = ["qa_sla_harness|qa_sla_harness|t|t|f|f"]
    if op == "writer":
        statement = "SET LOCAL ROLE qa_insert"
    elif op == "peer":
        statement = "SELECT qa_step.trial(NULL,NULL,NULL,NULL)"
    else:
        prefix += """SET LOCAL ROLE qa_caller;
SELECT session_user,current_user,has_schema_privilege(current_user,'qa_step','CREATE'),
    has_function_privilege('qa_step.trial(uuid,text,integer,jsonb)','EXECUTE'),
    has_function_privilege('qa_step.enforce()','EXECUTE'),
    EXISTS (SELECT 1 FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r'
            AND (has_any_column_privilege(oid,'INSERT,UPDATE') OR has_table_privilege(oid,'DELETE,TRUNCATE')));
"""
        expected.append("qa_sla_harness|qa_caller|f|t|f|f")
        if op == "direct":
            statement = "INSERT INTO public.workflow_runs DEFAULT VALUES"
        else:
            assert op == "trial" and len(data) == 4
            event, owner, generation, snap = data
            assert type(generation) is int and re.fullmatch(r"legacy-fixture:\d+:[a-f0-9-]{36}", owner)
            # Only hex, canonical UUID, decimal and the checked fixture label enter psql.
            payload = json.dumps(snap, allow_nan=False).encode().hex()
            statement = (f"SELECT qa_step.trial('{UUID(event)}','{owner}',{generation},"
                         f"convert_from(decode('{payload}','hex'),'UTF8')::jsonb)")
    # Only the final statement may fail. Preserve the actual server SQLSTATE.
    result = socket_sql(LOGIN, prefix + "\\set ON_ERROR_STOP off\n" + statement +
                        ";\n\\echo :SQLSTATE\n\\set ON_ERROR_STOP on\nROLLBACK;\n")
    if result[:-1] != expected or not re.fullmatch("[A-Z0-9]{5}", result[-1]):
        raise RuntimeError("restricted session identity or ACL mismatch")
    return result[-1]


def main():
    assert __debug__ and os.environ["RUNNER_ENVIRONMENT"] == "github-hosted"
    assert os.environ["GITHUB_REF"] == "refs/heads/development"
    assert sys.argv[1:5] == ["sudo", "-n", "-u", "goalfixture"]
    ready = False
    with subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, bufsize=1) as test:
        try:
            for line in test.stdout:
                if not line.startswith(MARK):
                    if re.fullmatch(r"\d+ (?:passed|failed|error)[a-z0-9 ,.]+", line.strip()):
                        print(line.strip())
                    frame = re.search(r"qualify_sla_workflow_insert\.py:(\d+): in ", line)
                    if frame:
                        print("fence: test line", frame[1])
                    state = re.search(r"AssertionError: \('([0-9A-Z]{5})'", line)
                    if state:
                        print("fence: test SQLSTATE", state[1])
                    continue
                op, data = json.loads(line[len(MARK):])
                if not ready:
                    assert op == "bootstrap"
                    provision(data)
                    ready = True
                    reply = "ready"
                else:
                    assert op in ("writer", "peer", "direct", "trial")
                    try:
                        reply = restricted(op, data)
                    except RuntimeError:
                        # Let the isolated test finalize its failed JUnit case.
                        print("unavailable", file=test.stdin, flush=True)
                        test.stdout.read()
                        raise
                    print("fence: restricted", op, reply, flush=True)
                print(reply, file=test.stdin, flush=True)
        finally:
            test.stdin.close()
    assert ready and test.returncode == 0


if __name__ == "__main__":
    main()
