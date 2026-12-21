"""CH-21 bounded concurrent extension of measure_goal_reads, on the same startup pair.

Four signed members each list the same 12 Goals and open one returned record
per wave. Rotate through all IDs. One first wave, five warm-ups, 25 timed warm
waves (100 journeys). No client retries, discarded samples or speed gate.
Measure process CPU over the warm block once, never sum overlapping CPU times.
"""
import asyncio
from contextlib import AsyncExitStack, ExitStack
from contextvars import ContextVar
import json
from pathlib import Path
import resource
import sys
from time import perf_counter_ns, process_time_ns, time
from uuid import UUID

from measure_goal_reads import (
    ACTOR, DDL, FOREIGN, GOAL, ORG, OTHER, SAMPLES, TITLE, WARMUPS,
    CountReads, check_dispatch, observe_dispatch, pg_cluster,
)

MEMBERS = [ACTOR] + [str(UUID(int=n)) for n in (6, 7, 8)]
CLIENTS = len(MEMBERS)
COHORT = {GOAL: (TITLE, "active")}
SETUP = DDL + "".join(
    f"INSERT INTO organization_members(org_id,user_id) VALUES ('{ORG}','{member}');"
    for member in MEMBERS[1:])
for i in range(1, 12):
    key = str(UUID(int=100 + i))
    title, status = f"Resolve queue {i}", ("active", "paused", "completed")[i % 3]
    COHORT[key] = (title, status)
    SETUP += (f"INSERT INTO goals(id,org_id,objective,status,created_at) VALUES "
              f"('{key}','{ORG}','{title}','{status}','2026-12-{i + 1:02d}T00:00:00Z');")
ORDER = list(reversed(COHORT))
WAVES = SAMPLES // CLIENTS
BOUND = ContextVar("signed_reader")


async def journey(http, client, index):
    token = BOUND.set(client)
    try:
        offset = len(client.db.calls)
        start = perf_counter_ns()
        listing = await http.get("/api/goals")
        listing.raise_for_status()
        items = listing.json()["goals"]
        chosen = items[index]
        detail = await http.get("/api/goals/" + chosen["id"])
        detail.raise_for_status()
        row = detail.json()["goal"]
        end = perf_counter_ns()
        assert listing.status_code == detail.status_code == 200
        assert [item["id"] for item in items] == ORDER and row == chosen
        assert all(item["orgId"] == ORG and (item["objective"], item["status"]) == COHORT[item["id"]]
                   for item in items)
        return dict(start=start, end=end, index=index, sql=len(client.db.calls) - offset,
                    statuses=[listing.status_code, detail.status_code])
    finally:
        BOUND.reset(token)


async def exercise(app, clients, headers):
    import httpx

    async with AsyncExitStack() as stack:
        readers = [await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
            headers=h, trust_env=False)) for h in headers]

        async def wave(n):
            samples = await asyncio.gather(*(
                journey(http, clients[i], (i + n) % len(ORDER)) for i, http in enumerate(readers)))
            # Intersect journey intervals. No claim of simultaneous SQL execution.
            assert max(r["start"] for r in samples) < min(r["end"] for r in samples)
            return samples

        first = await wave(0)
        warmups = [await wave(i + 1) for i in range(WARMUPS)]
        cpu = process_time_ns()
        start = perf_counter_ns()
        warm = [await wave(1 + WARMUPS + i) for i in range(WAVES)]
        return dict(first=first, warmups=warmups, warm=warm, wall_ns=perf_counter_ns() - start,
                    cpu_ns=process_time_ns() - cpu, peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def test_concurrent_goal_reads(monkeypatch, record_testsuite_property):
    with pg_cluster(SETUP) as pg:
        assert "app.main" not in sys.modules
        cpu = process_time_ns()
        start = perf_counter_ns()
        from app.main import app
        from fastapi.testclient import TestClient

        with TestClient(app) as http:
            boot = dict(wall_ns=perf_counter_ns() - start, cpu_ns=process_time_ns() - cpu,
                        peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
            import jwt
            import psycopg
            import pytest
            from app.auth import dependencies
            from app.config import get_settings
            from app.routers import goals
            from tests.db.test_objective_receipt_outcome_pg import Client

            settings = get_settings()
            assert settings.app_env == "test" and settings.disable_ai
            now = int(time())
            headers = []
            with ExitStack() as stack, monkeypatch.context() as patch:
                clients = []
                for member in MEMBERS:
                    signed = jwt.encode(dict(sub=member, aud=settings.jwt_audience, iss=settings.jwt_issuer,
                                             iat=now, exp=now + 300), settings.supabase_jwt_secret, algorithm="HS256")
                    headers.append({"Authorization": f"Bearer {signed}", "x-org-id": ORG})
                    db = stack.enter_context(psycopg.connect(host=pg.host, port=pg.port, dbname="postgres",
                                                             user="postgres", autocommit=True))
                    db.execute("SET default_transaction_read_only = on")
                    assert db.execute("SHOW transaction_read_only").fetchone() == ("on",)
                    clients.append(Client(CountReads(db)))
                assert len({c.db.db.info.backend_pid for c in clients}) == CLIENTS
                patch.setattr(dependencies, "_get_cached_service_client", lambda _: BOUND.get())
                patch.setattr(goals, "shared_service_client", lambda *_: BOUND.get())
                with observe_dispatch() as counts:
                    report = http.portal.call(exercise, app, clients, headers)
                    dispatch = {k: counts[k] for k in ("list", "detail", "router", "adapter")}
                    check_dispatch(dispatch, CLIENTS * (1 + WARMUPS) + SAMPLES)
                    from app.services.providers.openai_adapter import OpenAIAdapter
                    from app.services.providers.base import CompletionOptions, ProviderUnavailableError

                    offline = OpenAIAdapter(client_getter=lambda: None, api_key_getter=lambda: "")
                    with pytest.raises(ProviderUnavailableError):
                        asyncio.run(offline.complete([], "fixture", CompletionOptions()))
                    assert counts["adapter"] == 1
                    with pytest.raises(ValueError, match="unexpected model dispatch"):
                        check_dispatch(dict(counts), CLIENTS * (1 + WARMUPS) + SAMPLES)
                token = BOUND.set(clients[0])
                try:
                    assert http.get("/api/goals").status_code == 401
                    assert http.get("/api/goals/" + FOREIGN, headers=headers[0]).status_code == 404
                    assert http.get("/api/goals", headers={**headers[0], "x-org-id": OTHER}).status_code == 403
                finally:
                    BOUND.reset(token)
        report.update(startup=boot, dispatch=dispatch, adapter_control=counts["adapter"])
        record_testsuite_property("concurrent", json.dumps(report))
        summarize(report)


def summarize(report):
    def ms(ns):
        return round(ns / 1_000_000, 4)

    assert len(report["warmups"]) == WARMUPS and len(report["warm"]) == WAVES
    waves = [report["first"], *report["warmups"], *report["warm"]]
    for n, rows in enumerate(waves):
        assert len(rows) == CLIENTS
        assert max(r["start"] for r in rows) < min(r["end"] for r in rows)
        for i, r in enumerate(rows):
            assert r["statuses"] == [200, 200] and r["index"] == (i + n) % len(ORDER)
            assert r["sql"] == (2 if n else 4)
    for i in range(CLIENTS):
        assert {rows[i]["index"] for rows in report["warm"]} == set(range(len(ORDER)))
    check_dispatch(report["dispatch"], CLIENTS * len(waves))
    assert report["adapter_control"] == 1
    times = sorted(r["end"] - r["start"] for w in report["warm"] for r in w)
    assert len(times) == SAMPLES == 100 and times[0] > 0
    return dict(startup_ms=ms(report["startup"]["wall_ns"]), startup_cpu_ms=ms(report["startup"]["cpu_ns"]),
                first_ms=[ms(r["end"] - r["start"]) for r in report["first"]],
                warm_nearest_rank_ms={f"p{p}": ms(times[p - 1]) for p in (50, 95, 99)},
                warm_wall_ms=ms(report["wall_ns"]), warm_cpu_ms=ms(report["cpu_ns"]),
                peak_rss_kib=report["peak_rss_kib"], dispatch=report["dispatch"],
                warm_sql=sum(r["sql"] for w in report["warm"] for r in w),
                total_sql=sum(r["sql"] for w in waves for r in w),
                errors=sum(code != 200 for w in waves for r in w for code in r["statuses"]))


if __name__ == "__main__":
    from xml.etree import ElementTree as ET

    summaries = {}
    for arm in ("A", "B"):
        tree = ET.parse(Path("goal-evidence") / f"{arm}.xml")
        case, = tree.iter("testcase")
        assert case.get("name") == "test_concurrent_goal_reads"
        assert all(tree.find(".//" + k) is None for k in ("skipped", "error", "failure"))
        payload, = [p.get("value") for p in tree.iter("property") if p.get("name") == "concurrent"]
        summaries[arm] = summarize(json.loads(payload))
    print(json.dumps(summaries, sort_keys=True, indent=2))
