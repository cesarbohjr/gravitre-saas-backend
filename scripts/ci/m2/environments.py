"""The end of journey.py joined: one workspace with a Goal, an app and a document in Staging, and another document in Production.

The same question, spoken and typed, reads only the document of the environment that is picked. What was asked about in Staging can't
be started from Production by a spoken yes, a typed yes or the Approve button, nor its run approved there. Back in Staging it can, once,
and the run, its one change, its receipt and its charge are Staging's.
"""
from __future__ import annotations

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

import __main__ as j
import psycopg
import speed

PAPERS = {"production": "PAPER-PRODUCTION", "staging": "PAPER-STAGING"}
ELSEWHERE = "This was prepared in your other environment"


@contextmanager
def picked(environment: str) -> Iterator[None]:
    before, j.WHERE["environment"] = j.WHERE["environment"], environment
    try:
        yield
    finally:
        j.WHERE["environment"] = before


def add_staging(_owner: dict, org: str) -> None:
    """Straight into the database: this workspace's plan, which its charges come from, allows one environment."""
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        db.execute("INSERT INTO environments (org_id, name, is_active) VALUES (%s, 'staging', true)", (org,))


def typed(case: dict, text: str, conversation: str | None = None) -> str:
    answer = j.ask_chat(case, case["requester"], text, conversation)
    assert answer.status_code == 200, answer.text[:300]
    parts = [json.loads(line[6:]) for line in answer.text.splitlines() if line.startswith("data: {")]
    return "".join(p.get("delta", "") for p in parts if p.get("type") == "text-delta")


def spoken(case: dict, text: str, conversation: str | None = None) -> str:
    line = j.OpenVoice({**case, "first": text}, case["requester"], conversation or str(uuid4()))
    try:
        assert line.first.get("environment") == j.WHERE["environment"], line.first
        return line.turn()["delivered"]
    finally:
        line.close()


def environments() -> None:
    # The journey before this one closed the shared ticket. A Goal to close it can't be prepared until it is open again.
    j.reset_ticket()
    ticket = j.fixture()["ticket"]["ticket"]
    assert ticket["status"] == 2, ticket
    with picked("staging"):
        case = j.saved_goal(before=add_staging)
        j.use_up_the_allowance(case)
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        for environment, paper in PAPERS.items():
            speed.add_paper(db, case["org"], paper, environment=environment)

    j.http.post(f"{j.STUB}/_m2/pace", json={"embed": 0.05})  # The stand-in finds documents by meaning only once it is told how long that takes.
    read: dict = {}
    for environment in PAPERS:
        for way, ask in (("spoken", spoken), ("typed", typed)):
            speed.quiet_model()
            began = time.time()
            with picked(environment):
                answer = ask(case, j.ASK + speed.TOO)
            speed.quiet_model()
            read[f"{way} in {environment}"] = {**{k: n for k, n in speed.papers(began, tuple(PAPERS.values())).items() if not k.endswith(" by")}, "answer": answer[-600:]}
    j.check("spoken_and_typed_read_only_the_picked_environments_document", len(read) == 4 and all(
        all((n > 0) == (paper == PAPERS[at.split(" in ")[1]]) for paper, n in seen.items() if paper != "answer") for at, seen in read.items()), read)

    def nothing_yet(name: str, *detail) -> None:
        j.check(name, not j.runs_of(case) and not j.writes_of(case) and not j.receipts_of(case) and not any(j.charges_of(case).values()), detail)

    chat, asks = case["conversation"], f"start the goal {j.STATEMENT}".lower().replace("%", " percent")
    asked_about = lambda text: asks in text.lower().replace("%", " percent")  # noqa: E731
    with picked("staging"):
        asked = spoken(case, j.START, chat)
    j.check("voice_asks_before_it_starts_the_staging_goal", asked_about(asked), asked)
    with picked("production"):
        tried = {"spoken": spoken(case, "Yes", chat), "typed": typed(case, "Yes", chat)}
        button = j.call("POST", f"/api/assistant/conversation/{chat}/execute", case["requester"], org=case["org"], body={"confirm": True}, ok=None)
    j.check("a_yes_in_production_is_told_where_it_was_prepared", all(ELSEWHERE in text for text in tried.values())
            and button.status_code == 409 and ELSEWHERE in button.text, [tried, button.status_code, button.text[:300]])
    nothing_yet("a_yes_in_production_started_nothing", tried)

    with picked("staging"):
        line = j.OpenVoice({**case, "first": "Yes"}, case["requester"], chat)
        again, confirmed = line.turn(), line.turn("Yes")
        runs = j.runs_of(case)
        j.check("back_in_staging_it_is_asked_again_and_then_starts_once", asked_about(again["delivered"]) and len(runs) == 1
                and runs[0]["status"] == "pending_approval", [again, confirmed, runs])
        run, charged = runs[0]["run_id"], j.charges_of(case)
    with picked("production"):
        refused = j.call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=case["org"], body={}, ok=None)
        time.sleep(2)
        j.check("a_staging_run_cannot_be_approved_from_production", refused.status_code in (404, 409)
                and j.runs_of(case)[0]["status"] == "pending_approval" and not j.writes_of(case), [refused.status_code, refused.text[:300]])
    with picked("staging"):
        j.call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=case["org"], body={})
        done = j.until("the run to end", 180, lambda: next((r for r in j.runs_of(case) if r["status"] in j.STOPPED), None))
        # The connection opened in Staging stays Staging's, whatever has been picked since.
        said = {"typed": typed(case, j.ASK)}
        with picked("production"):
            said["the open connection"] = line.turn(j.ASK)["delivered"]
        line.close()
    stored = j.rows("SELECT environment FROM workflow_runs WHERE id=%s", run)[0]["environment"]
    j.check("one_checked_change_one_receipt_one_charge_all_in_staging", done["status"] == "completed" and stored == "staging"
            and len(j.runs_of(case)) == len(j.writes_of(case)) == len(j.receipts_of(case)) == 1
            and j.charges_of(case) == charged and all(len(c) == 1 for c in charged.values()) and all(j.OUTCOME in text for text in said.values()),
            [done, stored, j.receipts_of(case), charged, j.charges_of(case), said])
    j.EVIDENCE["environments"] = {"read": read, "asked": asked, "in_production": tried, "again": again, "confirmed": confirmed, "said": said, "run": run}
