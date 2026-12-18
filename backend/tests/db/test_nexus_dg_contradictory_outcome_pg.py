"""NEXUS-DG-001 adversarial matrix, case A on real PostgreSQL: contradictory outcomes on one receipt.

Companion to ``tests/services/test_nexus_dg_learning_adversarial_matrix.py`` (which runs the same
production code over the in-memory store). Here the outcome ledger carries the real partial unique
indexes from the migrations, so "one decision per (ACTIONED row, metric, source record)" is proven at
the database, not only in the application check.

Real: the ACTIONED bridge, ``measure_actioned_row`` and its learning delivery, the strategy ledger
ranking and the planner's ``strategy_evidence``/``recommend_plan``, all through the ``World`` harness
of ``test_nexus_decision_genome_chain_pg`` (synthetic scope; the provider re-read is a fixture reader).
"""
import psycopg
import pytest
from psycopg.types.json import Jsonb

from app.services.strategy_performance_ledger import MIN_SAMPLES_FOR_UCB
from tests.db.pg_harness import requires_pg
from tests.db.test_nexus_decision_genome_chain_pg import METRIC, PLAY, RIVAL_AFTER, RIVAL_BEFORE, world  # noqa: F401


@requires_pg
@pytest.mark.parametrize("first_in_sla", [True, False], ids=["success_then_failure", "failure_then_success"])
def test_contradictory_reread_cannot_add_a_second_decision_or_a_second_vote(world, first_in_sla):  # noqa: F811
    """The first verified decision of a receipt is final; a contradicting re-read is not learned from.

    Two independent layers are exercised: the application check (``_existing_decisions``) makes the
    re-measurement a no-op, and the index ``intelligence_outcome_events_play_decision_uniq`` refuses a
    contradicting decision row written past that check. A later plan keeps exactly five votes.
    """
    rival = RIVAL_BEFORE if first_in_sla else RIVAL_AFTER       # five votes visibly move PLAY past its rival
    neutral = sorted([PLAY, rival])
    for i in range(MIN_SAMPLES_FOR_UCB - 1):
        world.measure(world.act(i), in_sla=first_in_sla)
    assert world.plan(rivals=(rival,))[:2] == (neutral, False)
    contested = world.act(100)
    first = world.measure(contested, in_sla=first_in_sla)
    assert (first.verified if first_in_sla else first.failed) >= 1, first.as_dict()
    order, used, evidence = world.plan(rivals=(rival,))
    assert (order, used) == (neutral[::-1], True)
    assert evidence[PLAY]["decidedSamples"] == MIN_SAMPLES_FOR_UCB and evidence[PLAY]["winRate"] == float(first_in_sla)

    def stored():
        return (world.rows("intelligence_outcome_events"), world.rows("intelligence_learning_signals"),
                world.rows("strategy_performance_records"))
    before = stored()

    # The source now says the opposite for the same receipt.
    again = world.measure(contested, in_sla=not first_in_sla)
    assert (again.verified, again.failed, again.assisted, again.errors) == (0, 0, 0, 0), again.as_dict()
    assert stored() == before

    # A writer that skipped the application check is refused by the database.
    decision, = world.rows("intelligence_outcome_events",
                           "metadata->>'verified_from_actioned_outcome_id'=%s AND metadata->>'metric_key'=%s",
                           (contested["id"], METRIC))
    contradiction = {**decision["metadata"], "counted_in_total": not first_in_sla,
                     "verification_state": "VERIFIED FAILURE" if first_in_sla else "VERIFIED SUCCESS"}
    with pytest.raises(psycopg.errors.UniqueViolation, match="intelligence_outcome_events_play_decision_uniq"):
        world.db.execute("INSERT INTO intelligence_outcome_events(org_id,outcome_event,workflow_run_id,metadata)"
                         " VALUES (%s,'play_business_result',%s,%s)",
                         (decision["org_id"], decision["workflow_run_id"], Jsonb(contradiction)))
    assert stored() == before
    receipt = contested["metadata"]["governed_receipt"]["receiptId"]
    vote, = [r for r in world.ledger() if r["metadata"]["governed_receipt_id"] == receipt]
    assert vote["outcome_polarity"] == ("win" if first_in_sla else "loss")
    assert world.plan(rivals=(rival,)) == (order, used, evidence)          # one credit, still five votes
