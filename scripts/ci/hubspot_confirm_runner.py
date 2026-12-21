"""Fixed, typed fixture IPC only. No general SQL channel or owner login."""
import json
import os
import re
import subprocess
import sys
from uuid import UUID

import sla_insert_runner as runner


def handle(op, args):
    assert op in {"publish", "publish_once", "inspect"}
    login = runner.LOGIN = "qa_hs_publish" if op != "inspect" else "qa_hs_read"
    prefix = f"""BEGIN;
    SET LOCAL statement_timeout='5s';
    SELECT session_user='{login}' AND current_user=session_user AND NOT pg_has_role(session_user,'qa_hs_guard','SET');"""
    assert str(UUID(args["goal"])) == args["goal"]
    if op == "inspect":
        assert set(args) == {"goal"}
        query = f"SELECT coalesce(used::text,'unused') FROM qa_hs.marker WHERE goal='{args['goal']}';"
    else:
        ids = "org actor env goal parent connector link slot generation".split()
        for k in ids:
            assert str(UUID(args[k])) == args[k]
        for k in ("selection","observed","field_digest"):
            assert re.fullmatch("[a-f0-9]{64}",args[k])
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?[+]00:00",args['revision'])
        assert type(args["until"]) is int and 0 < args["until"] < 10**16
        fields = ids + ["selection","observed","field_digest","revision"]
        assert set(args)==set(fields)|{"until"}
        values = ",".join("'" + args[k] + "'" for k in fields)
        query = f"""INSERT INTO qa_hs.marker({','.join(fields)},portal,record,expires)
             VALUES ({values},'23501','9001000',to_timestamp({args['until']}::numeric/1000000));"""
        if op=="publish_once":
            # Identical signed confirmations share the first immutable observation.
            # Never renew its deadline or overwrite the original generation.
            query=query.removesuffix(";")+" ON CONFLICT DO NOTHING;"
    result = runner.socket_sql(login, prefix + query + " COMMIT;")
    assert result[0]=="t"
    return result[1:]


if __name__=="__main__":
    assert __debug__ and os.environ["RUNNER_ENVIRONMENT"]=="github-hosted"
    assert os.environ["GITHUB_REF"]=="refs/heads/development"
    assert sys.argv[1:5]==["sudo","-n","-u","goalfixture"]
    with subprocess.Popen(sys.argv[1:],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1) as child:
        for line in child.stdout:
            if not line.startswith("HS_PROOF "):
                print(line,end="")
                continue
            try:
                response = handle(*json.loads(line[9:]))
            except Exception as exc:
                codes = re.findall(r"'([0-9A-Z]{5})'", str(exc)) if isinstance(exc,RuntimeError) else []
                print("issuer failure",type(exc).__name__,codes[:1])
                response = None
            print(json.dumps(response),file=child.stdin,flush=True)
    sys.exit(child.returncode)
