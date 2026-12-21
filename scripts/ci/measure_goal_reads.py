"""CH-21: two repetitions of one signed Goal list -> detail journey, not a speed gate.

Run each arm in a new interpreter with tests.offline_network_guard and pg_harness.
Cold = app.main import through TestClient lifespan entry. Interpreter, pytest,
database provision and fixture wiring are excluded. CPU and peak RSS are for
the Python process, including application background work, excluding PostgreSQL.
"""
from collections import Counter
from contextlib import contextmanager
import json
from pathlib import Path
import resource
import sys
from time import perf_counter_ns, process_time_ns, time
from uuid import UUID

from tests.db.pg_harness import pg_cluster

ORG, OTHER, ACTOR, GOAL, FOREIGN = (str(UUID(int=i)) for i in range(1, 6))
TITLE = "Resolve tickets before their deadline"
DDL = f"""
CREATE TABLE platform_admins(user_id uuid PRIMARY KEY);
CREATE TABLE organization_members(org_id uuid, user_id uuid, created_at timestamptz DEFAULT now());
INSERT INTO organization_members(org_id,user_id) VALUES ('{ORG}','{ACTOR}');
CREATE TABLE goals(id uuid PRIMARY KEY, org_id uuid, objective text, status text,
                   created_at timestamptz DEFAULT '2026-12-01T00:00:00Z');
INSERT INTO goals(id,org_id,objective,status) VALUES
    ('{GOAL}','{ORG}','{TITLE}','active'), ('{FOREIGN}','{OTHER}','Other goal','active');
"""
WARMUPS = 5
SAMPLES = 100


class CountReads:
    """Count completed SQL statements on the fixture connection, not HTTP or model calls."""

    def __init__(self, db):
        self.db = db
        self.calls = []

    def execute(self, statement, params):
        cursor = self.db.execute(statement, params)
        assert cursor.statusmessage.startswith("SELECT ")
        self.calls.append(cursor.statusmessage)
        return cursor


@contextmanager
def observe_dispatch():
    """Count function starts across ASGI threads, including imported aliases.

    A resumed coroutine is not another dispatch. Count router and adapter
    entry separately, without observing arguments or replacing methods.
    """
    from app.services import goal_records
    from app.services.model_router import ModelRouter, AnthropicAdapter, GeminiAdapter, OpenAIAdapter

    labels = {goal_records.list_goals.__code__: "list", goal_records.get_goal.__code__: "detail"}
    for method in ("complete", "prepare_stream", "stream"):
        labels[getattr(ModelRouter, method).__code__] = "router"
    for adapter in (OpenAIAdapter, AnthropicAdapter, GeminiAdapter):
        for method in ("complete", "stream", "embed"):
            labels[getattr(adapter, method).__code__] = "adapter"
    counts = Counter()

    def started(code, offset):
        counts[labels[code]] += 1

    monitor = sys.monitoring  # Python 3.12 on the isolated measurement runner
    tool = next(i for i in (3, 4) if monitor.get_tool(i) is None)
    monitor.use_tool_id(tool, "goal-read-dispatch")
    try:
        monitor.register_callback(tool, monitor.events.PY_START, started)
        for code in labels:
            monitor.set_local_events(tool, code, monitor.events.PY_START)
        yield counts
    finally:
        for code in labels:
            monitor.set_local_events(tool, code, 0)
        monitor.register_callback(tool, monitor.events.PY_START, None)
        monitor.free_tool_id(tool)


def check_dispatch(counts, journeys):
    expected = {"list": journeys, "detail": journeys, "router": 0, "adapter": 0}
    if counts != expected:
        raise ValueError("unmatched signed route or unexpected model dispatch")


def measure(http, store, headers):
    offset = len(store.calls)
    cpu = process_time_ns()
    start = perf_counter_ns()
    listing = http.get("/api/goals", headers=headers)
    items = listing.json()["goals"]
    detail = http.get("/api/goals/" + items[0]["id"], headers=headers)
    row = detail.json()["goal"]
    elapsed = perf_counter_ns() - start
    used = process_time_ns() - cpu
    assert listing.status_code == detail.status_code == 200
    assert items == [row]
    assert (row["orgId"], row["id"], row["objective"], row["status"]) == (ORG, GOAL, TITLE, "active")
    return {"wall_ns": elapsed, "cpu_ns": used, "sql": len(store.calls) - offset}


def test_signed_goal_reads(monkeypatch, record_testsuite_property):
    with pg_cluster(DDL) as pg:
        assert "app.main" not in sys.modules
        cpu = process_time_ns()
        start = perf_counter_ns()
        from app.main import app
        from fastapi.testclient import TestClient

        with TestClient(app) as http:
            boot = {"wall_ns": perf_counter_ns() - start, "cpu_ns": process_time_ns() - cpu,
                    "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
            import jwt
            import psycopg
            from app.auth import dependencies
            from app.config import get_settings
            from app.routers import goals
            from tests.db.test_objective_receipt_outcome_pg import Client

            settings = get_settings()
            assert settings.app_env == "test" and settings.disable_ai
            now = int(time())
            signed = jwt.encode({"sub": ACTOR, "aud": settings.jwt_audience, "iss": settings.jwt_issuer,
                                 "iat": now, "exp": now + 300}, settings.supabase_jwt_secret, algorithm="HS256")
            headers = {"Authorization": f"Bearer {signed}", "x-org-id": ORG}
            with psycopg.connect(host=pg.host, port=pg.port, dbname="postgres", user="postgres",
                                 autocommit=True) as db, monkeypatch.context() as patch:
                db.execute("SET default_transaction_read_only = on")
                store = CountReads(db)
                client = Client(store)
                patch.setattr(dependencies, "_get_cached_service_client", lambda _: client)
                patch.setattr(goals, "shared_service_client", lambda *_: client)
                with observe_dispatch() as counts:
                    rows = [measure(http, store, headers) for _ in range(1 + WARMUPS + SAMPLES)]
                    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    dispatch = {k: counts[k] for k in ("list", "detail", "router", "adapter")}
                    check_dispatch(dispatch, len(rows))

                    # Untimed detector control. No client, credentials, request or retry.
                    import asyncio
                    import pytest
                    from app.services.providers.openai_adapter import OpenAIAdapter
                    from app.services.providers.base import CompletionOptions, ProviderUnavailableError

                    offline = OpenAIAdapter(client_getter=lambda: None, api_key_getter=lambda: "")
                    with pytest.raises(ProviderUnavailableError):
                        asyncio.run(offline.complete([], "fixture", CompletionOptions()))
                    assert counts == Counter({**dispatch, "adapter": 1})
                    with pytest.raises(ValueError, match="unexpected model dispatch"):
                        check_dispatch({k: counts[k] for k in dispatch}, len(rows))
                # Untimed refusal controls. Neither may influence the measured cache state.
                assert http.get("/api/goals").status_code == 401
                assert http.get("/api/goals/" + FOREIGN, headers=headers).status_code == 404
                assert http.get("/api/goals", headers={**headers, "x-org-id": OTHER}).status_code == 403
        report = {"dispatch": dispatch, "adapter_control": counts["adapter"],
                  "startup": boot, "first": rows[0], "warmups": rows[1:1+WARMUPS],
                  "warm": rows[1+WARMUPS:], "peak_rss_kib": peak}
        record_testsuite_property("goal_reads", json.dumps(report))


def summarize(report):
    def ms(ns):
        return round(ns / 1_000_000, 4)

    rows = report["warm"]
    if len(rows) != SAMPLES or len(report["warmups"]) != WARMUPS:
        raise ValueError("incomplete cohort")
    for row in [report["first"], *report["warmups"], *rows]:
        if row["wall_ns"] <= 0 or row["cpu_ns"] < 0 or row["sql"] < 2:
            raise ValueError("invalid sample")
    check_dispatch(report["dispatch"], 1 + WARMUPS + SAMPLES)
    if report["adapter_control"] != 1:
        raise ValueError("missing offline adapter control")
    times = sorted(row["wall_ns"] for row in rows)
    return {"dispatch": report["dispatch"], "adapter_control": report["adapter_control"],
            "startup_ms": ms(report["startup"]["wall_ns"]), "startup_cpu_ms": ms(report["startup"]["cpu_ns"]),
            "peak_rss_kib": report["peak_rss_kib"], "first_ms": ms(report["first"]["wall_ns"]),
            "first_sql": report["first"]["sql"], "warm_sql_histogram": dict(Counter(r["sql"] for r in rows)),
            "warm_total_cpu_ms": ms(sum(r["cpu_ns"] for r in rows)),
            "warm_nearest_rank_ms": {f"p{p}": ms(times[(p * SAMPLES + 99) // 100 - 1]) for p in (50, 95, 99)}}


if __name__ == "__main__":
    from xml.etree import ElementTree as ET

    reports = []
    for arm in ("A", "B"):
        tree = ET.parse(Path("goal-evidence") / f"{arm}.xml")
        [case] = tree.iter("testcase")
        if case.get("name") != "test_signed_goal_reads" or any(
                tree.find(".//" + k) is not None for k in ("skipped", "error", "failure")):
            raise SystemExit("incomplete signed journey")
        [payload] = [p.get("value") for p in tree.iter("property") if p.get("name") == "goal_reads"]
        reports.append(json.loads(payload))
    a, b = map(summarize, reports)
    if a["first_sql"] != b["first_sql"] or a["warm_sql_histogram"] != b["warm_sql_histogram"]:
        raise SystemExit("unmatched SQL counts")
    print(json.dumps({"A": a, "B": b}, sort_keys=True, indent=2))
