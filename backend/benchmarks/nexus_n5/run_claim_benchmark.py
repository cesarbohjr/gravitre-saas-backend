"""Nexus N5: outbox claim fairness benchmark (preregistered in prereg.json).

Runs on throwaway local PostgreSQL clusters only. Usage, from backend/:
    python -m benchmarks.nexus_n5.run_claim_benchmark [trials]
Writes benchmarks/nexus_n5/result.json.
"""
from __future__ import annotations

import json
import statistics
import sys
import threading
import time
import uuid
from pathlib import Path

import psycopg

from tests.db.pg_harness import REPO_ROOT, pg_cluster
from tests.db.test_domain_event_outbox_pg import BOOTSTRAP_SQL, CLAIM_TYPES_MIGRATION, MIGRATION

HERE = Path(__file__).resolve().parent
PREREG = json.loads((HERE / "prereg.json").read_text())
FAIR = REPO_ROOT / "supabase" / "migrations" / "20261213140100_nexus_n5_fair_outbox_claim.sql"
WORKERS = 4
LIMIT = 50


def _org(i: int) -> str:
    return str(uuid.UUID(int=0x5000 + i, version=4))


def _workload(scenario: str) -> tuple[str, list[str]]:
    """SQL that inserts the scenario's events, and the list of small-tenant org ids."""
    if scenario in ("burst", "crash"):
        big, small = _org(0), [_org(i) for i in range(1, 10)]
        parts = [f"SELECT '{big}'::uuid, 'a' || g, g FROM generate_series(1, 6000) g"]
        parts += [f"SELECT '{o}'::uuid, 's{i}-' || g, 6000 + {i} * 40 + g FROM generate_series(1, 40) g"
                  for i, o in enumerate(small)]
        orgs = [big, *small]
    else:
        orgs, small = [_org(i) for i in range(20)], []
        parts = [f"SELECT '{o}'::uuid, 't{i}-' || g, g * 20 + {i} FROM generate_series(1, 300) g"
                 for i, o in enumerate(orgs)]
    insert_orgs = ",".join(f"('{o}')" for o in orgs)
    sql = f"""
      INSERT INTO public.organizations (id) VALUES {insert_orgs} ON CONFLICT DO NOTHING;
      INSERT INTO public.domain_event_outbox (org_id, event_type, aggregate_type, aggregate_id, idempotency_key, available_at)
      SELECT org, 'bench.event', 'bench', key, key, now() - interval '1 hour' + seq * interval '1 microsecond'
        FROM ({' UNION ALL '.join(parts)}) AS w(org, key, seq);"""
    return sql, small


def _conninfo(pg) -> str:
    return f"host={pg.host} port={pg.port} user=postgres dbname=postgres"


def _drain(pg, crash: bool) -> dict:
    completions: dict[int, int] = {}
    rejected = 0
    lock = threading.Lock()
    crashed_ids: list[int] = []

    def worker(n: int) -> None:
        nonlocal rejected
        with psycopg.connect(_conninfo(pg), autocommit=False) as conn:
            first = True
            while True:
                rows = conn.execute("SELECT id FROM public.claim_domain_events(%s, %s, 60)",
                                    (f"w{n}", LIMIT)).fetchall()
                conn.commit()
                if not rows:
                    return
                ids = [r[0] for r in rows]
                if crash and n == 0 and first:
                    crashed_ids.extend(ids)  # this worker dies holding its lease
                    return
                first = False
                done = [conn.execute("SELECT public.complete_domain_event(%s, %s)", (i, f"w{n}")).fetchone()[0]
                        for i in ids]
                conn.commit()
                with lock:
                    for i, ok in zip(ids, done):
                        if ok:
                            completions[i] = completions.get(i, 0) + 1
                        else:
                            rejected += 1

    t0 = time.time()
    db_t0 = pg.value("SELECT extract(epoch FROM clock_timestamp())")
    threads = [threading.Thread(target=worker, args=(n,)) for n in range(WORKERS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if crash:
        # Simulate the lease running out, then let the survivors reclaim and deliver.
        pg.psql("UPDATE public.domain_event_outbox SET lease_expires_at = now() - interval '1 second' "
                "WHERE status = 'processing';")
        threads = [threading.Thread(target=worker, args=(n,)) for n in range(1, WORKERS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    wall = time.time() - t0
    return {"wall": wall, "db_t0": float(db_t0), "completions": completions, "rejected": rejected,
            "crashed_batch": len(crashed_ids)}


def _pct(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    return s[min(len(s) - 1, max(0, int(round(p / 100 * len(s))) - 1))]


def trial(variant: str, scenario: str) -> dict:
    scripts = [BOOTSTRAP_SQL, MIGRATION.read_text(), CLAIM_TYPES_MIGRATION.read_text()]
    if variant == "fair":
        scripts.append(FAIR.read_text())
    with pg_cluster(*scripts) as pg:
        sql, small = _workload(scenario)
        pg.psql(sql)
        total = int(pg.value("SELECT count(*) FROM public.domain_event_outbox"))
        run = _drain(pg, crash=scenario == "crash")
        rows = pg.value(
            "SELECT coalesce(json_agg(json_build_array(org_id, extract(epoch FROM delivered_at))), '[]') "
            "FROM public.domain_event_outbox WHERE status = 'delivered'")
        delivered = json.loads(rows)
        lat = [d[1] - run["db_t0"] for d in delivered]
        small_lat = [d[1] - run["db_t0"] for d in delivered if d[0] in small]
        return {
            "events": total,
            "delivered": len(delivered),
            "missing": total - len(delivered),
            "duplicates": sum(1 for c in run["completions"].values() if c > 1),
            "rejected_completions": run["rejected"],
            "crashed_batch": run["crashed_batch"],
            "throughput_eps": round(len(delivered) / run["wall"], 1),
            "p50_s": round(_pct(lat, 50), 4), "p95_s": round(_pct(lat, 95), 4), "p99_s": round(_pct(lat, 99), 4),
            "small_p99_s": round(_pct(small_lat, 99), 4) if small_lat else None,
        }


def main(trials: int) -> dict:
    results: dict = {"preregistration": PREREG["id"], "trials": trials, "scenarios": {}}
    for scenario in ("burst", "steady", "crash"):
        per = {}
        for variant in ("current", "fair"):
            runs = [trial(variant, scenario) for _ in range(trials)]
            med = {k: statistics.median([r[k] for r in runs]) for k in
                   ("throughput_eps", "p50_s", "p95_s", "p99_s")}
            if runs[0]["small_p99_s"] is not None:
                med["small_p99_s"] = statistics.median([r["small_p99_s"] for r in runs])
            per[variant] = {"runs": runs, "median": med,
                            "missing_total": sum(r["missing"] for r in runs),
                            "duplicates_total": sum(r["duplicates"] for r in runs)}
            print(scenario, variant, med, flush=True)
        results["scenarios"][scenario] = per

    s = results["scenarios"]
    checks = {
        "zero_missing_and_duplicate_effects": all(
            s[sc][v]["missing_total"] == 0 and s[sc][v]["duplicates_total"] == 0 for sc in s for v in s[sc]),
        "starvation_removed": all(
            s[sc]["fair"]["median"]["small_p99_s"] <= 0.25 * s[sc]["current"]["median"]["small_p99_s"]
            for sc in ("burst", "crash")),
        "throughput_cost": all(
            s[sc]["fair"]["median"]["throughput_eps"] >= 0.80 * s[sc]["current"]["median"]["throughput_eps"]
            for sc in s),
        "tail_latency_cost": s["steady"]["fair"]["median"]["p99_s"] <= 1.25 * s["steady"]["current"]["median"]["p99_s"],
    }
    results["checks"] = checks
    results["verdict"] = "PASS" if all(checks.values()) else "FAIL"
    results["not_measured"] = PREREG["not_measured"]
    results["gateClosure"] = False
    return results


if __name__ == "__main__":
    out = main(int(sys.argv[1]) if len(sys.argv) > 1 else PREREG["trials"])
    (HERE / "result.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({"checks": out["checks"], "verdict": out["verdict"]}, indent=1))
