"""Drive an isolated S2 measurement through the product scheduler's tick."""
import asyncio
from types import SimpleNamespace
from unittest.mock import patch


def measurement_tick(client, settings, *, org_id, clock):
    from app.schedulers import memory_promotion_scheduler as promotion
    from app.services import objective_capability_composer as composer, play_outcome_measurement
    from app.services import outcome_attribution_service as attribution

    summary = {}

    async def memory_evaluation(own_org):
        if own_org != org_id:
            raise RuntimeError("Unexpected organization in the isolated measurement tick")
        return summary

    service = attribution.OutcomeAttributionService(settings)
    # Scope and clock come from the disposable fixture; provider reads,
    # attribution, plan handling, and persistence are the actual services.
    with (
        patch.object(promotion, "get_active_org_ids", return_value=[org_id]),
        patch.object(promotion, "get_memory_promotion_service", return_value=SimpleNamespace(run_evaluation=memory_evaluation)),
        patch.object(attribution, "get_outcome_attribution_service", return_value=service),
        patch.object(service, "_client", return_value=client),
        patch.object(service, "_now", return_value=clock),
        patch.object(play_outcome_measurement, "_now", return_value=clock),
        patch.object(composer, "_now", return_value=clock),
    ):
        asyncio.run(promotion._run_promotion_eval(settings))
    return {"scheduler_tick_completed": "outcome_measurements_completed" in summary,
            "outcome_measurements_completed": summary.get("outcome_measurements_completed")}
