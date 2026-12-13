"""Nexus N5: tenant fairness of the outbox claim. Current behaviour versus the proposal, on a throwaway PostgreSQL."""
from __future__ import annotations

import concurrent.futures

import pytest

from tests.db.pg_harness import REPO_ROOT, pg_cluster, requires_pg
from tests.db.test_domain_event_outbox_pg import BOOTSTRAP_SQL, CLAIM_TYPES_MIGRATION, MIGRATION, ORG

pytestmark = requires_pg
PROPOSAL = REPO_ROOT / "supabase" / "migrations" / "20261213140100_nexus_n5_fair_outbox_claim.sql"
ORG_B = "33333333-3333-4333-8333-333333333333"


@pytest.fixture()
def pg():
    with pg_cluster(BOOTSTRAP_SQL, MIGRATION.read_text(), CLAIM_TYPES_MIGRATION.read_text()) as server:
        yield server


def _burst(pg) -> None:
    """Tenant A writes 300 events first; tenant B writes 5 afterwards."""
    pg.psql(f"""
      INSERT INTO public.domain_event_outbox (org_id, event_type, aggregate_type, aggregate_id, idempotency_key, available_at)
      SELECT '{ORG}', 'test.event', 'test', g::text, 'a' || g, now() - interval '1 hour' + g * interval '1 ms'
        FROM generate_series(1, 300) g;
      INSERT INTO public.domain_event_outbox (org_id, event_type, aggregate_type, aggregate_id, idempotency_key, available_at)
      SELECT '{ORG_B}', 'test.event', 'test', g::text, 'b' || g, now() - interval '1 minute'
        FROM generate_series(1, 5) g;""")


def _b_in_first_claim(pg) -> int:
    return int(pg.value(f"SELECT count(*) FROM public.claim_domain_events('w', 50, 60) c WHERE c.org_id = '{ORG_B}';"))


def test_current_claim_starves_a_small_tenant_behind_a_burst(pg):
    _burst(pg)
    assert _b_in_first_claim(pg) == 0  # the finding: B waits for six full batches of A


def test_proposal_interleaves_tenants_and_keeps_order_within_a_tenant(pg):
    pg.psql(PROPOSAL.read_text())
    _burst(pg)
    claimed = pg.value("SELECT string_agg(idempotency_key, ',' ORDER BY id) FROM public.claim_domain_events('w', 50, 60);")
    keys = claimed.split(",")
    assert sum(k.startswith("b") for k in keys) == 5 and len(keys) == 50
    a = [int(k[1:]) for k in keys if k.startswith("a")]
    assert a == list(range(1, 46))  # A's oldest, in order


def test_proposal_keeps_exactly_once_claims_under_concurrency_and_type_filter(pg):
    pg.psql(PROPOSAL.read_text())
    _burst(pg)

    def claim(i):
        return pg.value(f"SELECT coalesce(string_agg(id::text, ','), '') FROM public.claim_domain_events('w{i}', 40, 60);")

    ids: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for _ in range(10):  # rounds of six concurrent claimers until the backlog drains
            batch = [x for b in pool.map(claim, range(6)) for x in b.split(",") if x]
            ids += batch
            if not batch:
                break
    assert len(ids) == len(set(ids)) == 305  # every event claimed exactly once
    assert pg.value("SELECT count(*) FROM public.claim_domain_events('w', 10, 60, ARRAY[]::text[]);") == "0"
