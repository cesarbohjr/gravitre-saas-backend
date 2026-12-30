"""Start one saved Goal from a conversation (chat or Voice).

This adds no execution path. It names one Goal, pins the plan revision the person
was asked about, and calls the start the Goals page uses. Starting never approves:
the run still waits for its own approver, and the Play claim makes the same person's
repeated start of a revision return the run that already exists.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from app.services.objective_progress_read import ObjectiveReadRefused, _readable_objectives, authorize_objective_read

logger = logging.getLogger(__name__)

NOT_ALLOWED = "Starting a Goal needs a signed-in member of this workspace who can run work."
WHICH_GOAL = "I need to know which Goal to start. Say its name as it's saved, or start it from the Goals page."
NOT_READY = "That Goal has no plan to start yet. Open it on the Goals page first."
CHANGED = "That Goal's plan changed after I asked you. Nothing was started. Ask me again to use the current plan."
OPEN_GOAL = "I couldn't start that Goal. Open it on the Goals page to see what it needs."
UNRESOLVED = ("An earlier start of that Goal left no run, so I can't say it's running and I didn't start it again. "
              "Open it on the Goals page.")


def as_said(text: Any) -> str:
    """A saved "15%" is heard as "15 percent", so both are read the same way."""
    return re.sub(r"\s*%|\bper cent\b", lambda m: " percent" if "%" in m[0] else "percent", str(text or ""), flags=re.IGNORECASE)


_HESITATIONS = frozenset({"uh", "uhh", "um", "umm", "uhm", "erm", "hmm"})  # Not "er": a goal can be about the ER.


def _words(text: Any) -> str:
    """The words of a name, without "um" and with a word said twice in a row counted once, as people say it aloud. Never a number: 5.5% isn't 5%."""
    said = [w for w in re.findall(r"[a-z0-9]+", as_said(text).lower()) if w not in _HESITATIONS]
    return " ".join(w for i, w in enumerate(said) if i == 0 or w != said[i - 1] or not w.isalpha())


def resolve_goal_to_start(
    client: Any, *, org_id: str, environment_name: str, actor_id: str | None,
    objective_id: str | None = None, query: str = "",
) -> dict[str, Any]:
    """Exactly one Goal with its current revision, or ``{"error"}``. Never guesses between two."""
    from app.services.objective_continuation import current_execution_role

    if not actor_id or current_execution_role(client, org_id, actor_id) is None:
        return {"error": NOT_ALLOWED}
    listed = _readable_objectives(client, org_id, environment_name)
    wanted = str(objective_id or "").strip().lower()
    spoken = f" {_words(query)} "
    matches = [g for g in listed if str(g["objectiveId"]).lower() == wanted] if wanted else [
        g for g in listed if _words(g["statement"]) and f" {_words(g['statement'])} " in spoken]
    if len(matches) != 1:
        return {"error": WHICH_GOAL}
    goal_id = str(matches[0]["objectiveId"])
    try:
        goal = authorize_objective_read(client, org_id, environment_name, goal_id)
    except ObjectiveReadRefused:
        return {"error": WHICH_GOAL}
    revision = str((goal.get("plan") or {}).get("id") or "")
    if not revision or goal.get("status") not in {"draft", "active"}:
        return {"error": NOT_READY}
    return {"objectiveId": goal_id, "revisionId": revision, "statement": str(goal.get("objective") or "Goal")}


async def start_goal(
    client: Any, settings: Any, *, org_id: str, environment_name: str, actor_id: str,
    objective_id: str, revision_id: str,
) -> dict[str, Any]:
    """Start the pinned revision through the Goals route's own function."""
    from fastapi import HTTPException

    from app.routers.goals import ObjectiveExecuteRequest, _execute_objective
    from app.services.objective_continuation import current_execution_role
    from app.services.pending_goal_recommendation import process_reviewer

    role = current_execution_role(client, org_id, actor_id)
    if role is None:
        return {"error": NOT_ALLOWED}
    try:
        result = await _execute_objective(
            objective_id, ({"user_id": actor_id}, org_id, role), environment_name, settings,
            None, process_reviewer(), ObjectiveExecuteRequest(revisionId=revision_id),
        )
    except HTTPException as exc:
        if exc.status_code >= 500:
            raise  # the outcome is unknown, so the caller must not say nothing ran
        logger.warning("assistant_goal_start_refused objective_id=%s status=%s detail=%s",
                       objective_id, exc.status_code, exc.detail)
        return {"error": CHANGED if "revision changed" in str(exc.detail).lower() else OPEN_GOAL}
    steps = result.get("steps") or []
    step = next((s for s in steps if s.get("state") in {"started", "existing_execution"}), None)
    if step is None:
        logger.warning("assistant_goal_start_not_started objective_id=%s steps=%s", objective_id,
                       [(s.get("playKey"), s.get("state"), s.get("reason")) for s in steps])
        return {"error": OPEN_GOAL}
    rows = (client.table("play_runs").select("workflow_run_ids").eq("org_id", org_id)
            .eq("id", step["playRunId"]).limit(1).execute().data or [])
    runs = [str(r) for r in (rows[0].get("workflow_run_ids") if rows else None) or []]
    if step["state"] == "existing_execution" and not runs:
        # The Play was reserved but its workflow was refused: a failed start, not one that is under way.
        logger.warning("assistant_goal_start_unresolved objective_id=%s play_run_id=%s", objective_id, step["playRunId"])
        return {"error": UNRESOLVED}
    return {"objectiveId": objective_id, "revisionId": revision_id, "started": step["state"] == "started",
            "playRunId": step["playRunId"], "runId": runs[0] if len(runs) == 1 else None,
            "status": step.get("runStatus"),
            "otherStepsNotStarted": sum(s.get("state") != "started" for s in steps if s is not step)}
