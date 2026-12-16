"""Voice reads the same attested, measured Core outcome, with no provider traffic."""
from app.services.pipecat_voice.voice_goal_readback import render_goal_progress
from tests.db import test_objective_progress_assistant_read_pg as core
from tests.db.pg_harness import requires_pg
from tests.db.test_nexus_decision_genome_chain_pg import METRIC, ORG, attested_world
from tests.db.test_objective_receipt_outcome_pg import _Query


@requires_pg
def test_voice_reads_exactly_one_receipt_credited_nexus_outcome(attested_world, monkeypatch):
    world = attested_world
    world.db.execute("CREATE TABLE organization_members(org_id uuid, user_id uuid, role text)")
    world.db.execute("INSERT INTO organization_members VALUES (%s,%s,'member')", (ORG, core.ACTOR))
    eq = _Query.eq
    monkeypatch.setattr(_Query, "eq", lambda q,k,v: eq(q,k,str(v).lower() if isinstance(v,bool) else v))
    actioned = world.act(197, attest=True)
    assert actioned["recommendation_id"] == "rec-197"
    pending = core._read(world.client)
    assert pending["success"] and not pending["result"]["attributedToObjective"]
    assert "still being confirmed" in render_goal_progress(pending, conversation_id=core.CONV)
    assert world.measure(actioned, account="wrong-account").verified == 0
    assert not core._read(world.client)["result"]["attributedToObjective"]
    assert world.measure(actioned).verified > 0
    counts = core._counts(world.db)
    outcome = core._read(world.client)
    assert outcome["result"]["attributedToObjective"][METRIC] == 1
    assert render_goal_progress(outcome, conversation_id=core.CONV).startswith(
        "Verified and credited to this goal: 1 tickets resolved within SLA.")
    assert render_goal_progress(outcome, conversation_id=core.OTHER_CONV) is None
    assert core._counts(world.db) == counts
    assert world.measure(actioned).verified == 0
    assert core._read(world.client)["result"]["attributedToObjective"][METRIC] == 1
