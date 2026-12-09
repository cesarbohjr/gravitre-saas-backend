"""Submit an evidence-backed opportunity through the canonical Play runtime."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from fastapi import HTTPException

from app.config import Settings
from app.services.offline_play_submission import OfflinePlaySubmission, require_offline


class CurrentOpportunityAssessment(Protocol):
    def __call__(
        self, *, user: dict[str, Any], org_id: str, environment_name: str, settings: Settings,
    ) -> dict[str, Any]: ...


class OpportunityReviewRequired(HTTPException):
    def __init__(self) -> None:
        super().__init__(409, "Opportunity changed or is no longer available; review it again")


@dataclass(frozen=True, slots=True)
class OpportunityReadback:
    """The server-owned recommendation inputs actually offered to Voice."""

    opportunity_id: str
    play_key: str
    installation_id: str
    workflow_id: str
    crm_run_id: str
    analytics_run_id: str

    @classmethod
    def from_assessment(cls, assessment: dict[str, Any], opportunity_id: str) -> OpportunityReadback:
        if not isinstance(assessment, dict):
            raise OpportunityReviewRequired()
        entries = assessment.get("opportunities")
        runs = assessment.get("source_runs")
        if not isinstance(entries, list) or not isinstance(runs, dict):
            raise OpportunityReviewRequired()
        candidates = [row for row in entries if isinstance(row, dict) and row.get("id") == opportunity_id]
        if len(candidates) != 1 or candidates[0].get("status") != "REVIEW_REQUIRED":
            raise OpportunityReviewRequired()
        row = candidates[0]
        values = (opportunity_id, row.get("play_key"), row.get("installation_id"), row.get("workflow_id"),
                  runs.get("crm"), runs.get("analytics"))
        if not all(isinstance(value, str) and value and value.strip() == value for value in values):
            raise OpportunityReviewRequired()
        return cls(*values)


async def submit_confirmed_opportunity(
    *,
    opportunity_id: str,
    confirmed_submission: bool,
    agent_job_id: str | None,
    member: tuple[dict[str, Any], str, str],
    environment_name: str,
    settings: Settings,
    assess_current: CurrentOpportunityAssessment,
    offline_submission: OfflinePlaySubmission | None = None,
    reviewed_opportunity: OpportunityReadback | None = None,
) -> dict[str, Any]:
    """Submit the current installed Play for approval, never approve it.

    Internal callers must supply an authenticated workspace member and a
    server-owned assessor which recomputes evidence from current records for
    that member's organization and selected environment.
    """
    from app.routers.plays import RunPlayRequest, run_play, _run_play

    user, org_id, role = member
    if confirmed_submission is not True:
        raise HTTPException(status_code=409, detail="Explicit Play handoff confirmation required")
    if offline_submission is not None:
        require_offline(settings, environment_name)
    assessment = assess_current(user=user, org_id=org_id, environment_name=environment_name, settings=settings)
    if reviewed_opportunity is not None:
        if (offline_submission is None
                or reviewed_opportunity.workflow_id != str(offline_submission.workflow_id)
                or OpportunityReadback.from_assessment(assessment, opportunity_id) != reviewed_opportunity):
            raise OpportunityReviewRequired()
    candidates = [
        item for item in assessment.get("opportunities", [])
        if item.get("id") == opportunity_id
    ]
    if len(candidates) != 1:
        raise HTTPException(status_code=404, detail="Opportunity not available")
    candidate = candidates[0]
    if candidate["status"] != "REVIEW_REQUIRED" or not (
        candidate.get("play_key") and candidate.get("installation_id") and candidate.get("workflow_id")
    ):
        raise HTTPException(status_code=409, detail="A tenant-installed, workflow-bound Play is required")
    # This request never supplies approval or writes directly. Existing
    # run_play enforces all provider, installation, approval and policy checks.
    # The optional Agent attribution is validated inside the canonical Play
    # dispatch, immediately before any run is created. Legacy handoffs retain
    # their original route; neither path can grant workflow approval.
    dispatch = _run_play if agent_job_id is not None or offline_submission is not None else run_play
    lineage_args = ({"agent_job_id": agent_job_id,
                     "expected_workflow_id": candidate["workflow_id"]}
                    if agent_job_id is not None else {})
    if offline_submission is not None:
        lineage_args["offline_submission"] = offline_submission
    result = await dispatch(
        candidate["play_key"],
        RunPlayRequest(
            installationId=candidate["installation_id"],
            opportunityId=opportunity_id,
            sourceRunIds={
                "crm": assessment["source_runs"]["crm"],
                "analytics": assessment["source_runs"]["analytics"],
            },
        ),
        member=(user, org_id, role),
        environment_name=environment_name,
        settings=settings,
        **lineage_args,
    )
    return {
        "opportunityId": opportunity_id,
        "playKey": candidate["play_key"],
        "workflowId": candidate["workflow_id"],
        "canonicalPlayResult": result,
        "approvalGrantedByIntelligence": False,
        "businessOutcome": "NOT_MEASURED",
    }
