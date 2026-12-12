"""Voice versus Web on Integration's seeded signed-in Goal readback (#638, 7658067309).

Integration's evidence (``claude/sleepy-euler-bwxrqq`` 55547a535,
``goal-readback-signed-in-run.json``) records the authorized ``/progress``
response and the rendered Web Goal row for three seeded Goals on development
f32b5b9d. Core's own tests pin the assistant read to that route, so each
recorded response is wrapped here in the assistant tool's envelope (current
scope, the Goal's statement) and rendered as Voice would speak it.

Seeded evidence, not an M1 outcome. The ``metricKey`` (``sla_compliance``, a
workspace-wide percent) not matching the statement ("Resolve 10 more tickets
within SLA") is Core's compile to decide; Voice must not turn it into a claim
that the Goal's target was reached, nor into credit for this Goal.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest

from app.services.pipecat_voice.voice_goal_readback import render_goal_progress

CONV = "00000000-0000-4000-8000-0000000000c1"
STATEMENT = "Resolve 10 more tickets within SLA"
_WORKSPACE = {"metricKey": "sla_compliance", "current": 66.66666666666666, "target": 10.0, "remaining": 0.0,
              "metrics": [{"metricKey": "sla_compliance", "value": 66.66666666666666, "unit": "percent",
                           "status": "verified"}]}
# ``metrics`` is not in Integration's recorded subset: this entry is rebuilt from
# Core's MSP metric definition (``sla_compliance``, unit ``percent``) and the
# recorded ``current``. Route fields below are as recorded (values verbatim);
# Web copy as rendered.
CASES = {
    "partial": (
        {"attributedToObjective": {"mttr": 240.0, "tickets_rescued": 1.0, "tickets_resolved_within_sla": 1.0,
                                   "tickets_resolved": 1.0},
         "measurementsAwaitingVerification": 1, "actionsAwaitingVerification": 1,
         "measurementsClosedWithoutCredit": 0, "verifiedWithoutReceipt": 0},
        "1 measurement still being confirmed",
    ),
    "terminal_no_credit": (
        {"attributedToObjective": {"mttr": 240.0, "tickets_rescued": 1.0, "tickets_resolved": 1.0},
         "measurementsAwaitingVerification": 0, "actionsAwaitingVerification": 0,
         "measurementsClosedWithoutCredit": 2, "verifiedWithoutReceipt": 0},
        "2 measurements closed without credit",
    ),
    "fully_credited": (
        {"attributedToObjective": {"mttr": 240.0, "tickets_rescued": 1.0, "tickets_resolved_within_sla": 1.0,
                                   "tickets_resolved": 1.0, "mtta": 15.0},
         "measurementsAwaitingVerification": 0, "actionsAwaitingVerification": 0,
         "measurementsClosedWithoutCredit": 0, "verifiedWithoutReceipt": 0},
        "Verified in the source system",
    ),
}
_REACHED = re.compile(r"\b(reached|met|achieved|hit|on track|done|complete[d]?|remaining)\b", re.IGNORECASE)


def _spoken(case: str) -> str:
    fields, _ = CASES[case]
    result = {"objectiveId": f"goal-{case}", "statement": STATEMENT, "status": "active", **_WORKSPACE, **fields,
              "scope": {"environment": "synthetic", "conversationId": CONV, "turnId": "turn-1",
                        "readAt": datetime.now(timezone.utc).isoformat(), "cached": False}}
    line = render_goal_progress({"success": True, "tool": "assistant_objective_progress", "result": result,
                                 "data": result}, conversation_id=CONV)
    assert line is not None
    return line


@pytest.mark.parametrize("case", list(CASES))
def test_voice_agrees_with_the_web_row_on_pending_and_closed(case):
    line = _spoken(case)
    web = CASES[case][1]
    if case == "partial":
        assert "1 measurement is still being confirmed" in line and web.startswith("1 measurement")
        assert "closed without credit" not in line
    elif case == "terminal_no_credit":
        assert "2 measurements closed without credit, and that's final." in line and web.startswith("2 measurements")
        assert "being confirmed" not in line
    else:
        assert "being confirmed" not in line and "closed without credit" not in line


@pytest.mark.parametrize("case", list(CASES))
def test_a_workspace_metric_is_never_said_as_goal_credit_or_a_reached_target(case):
    line = _spoken(case)
    # The headline key is not a credited metric of this Goal, so no credit is said in it.
    assert "Verified and credited to this goal" not in line
    assert "none yet in SLA compliance" in line
    assert "Measured independently, SLA compliance stands at" in line
    assert not _REACHED.search(line), line
    # Other credited metrics (mttr 240 and so on) are not spoken as this Goal's metric.
    assert "240" not in line and "mttr" not in line.lower()


def test_the_measured_value_carries_its_unit_like_the_web_headline():
    # Web headline: "66.7% of 10%".
    assert "SLA compliance stands at 66.7 percent, against a target of 10 percent." in _spoken("partial")


def _spoken_with(metric_key: str, current, target, metrics) -> str:
    result = {"objectiveId": "goal-u", "statement": "", "status": "active", "metricKey": metric_key,
              "current": current, "target": target, "metrics": metrics, "attributedToObjective": {},
              "measurementsAwaitingVerification": 0, "actionsAwaitingVerification": 0,
              "measurementsClosedWithoutCredit": 0, "verifiedWithoutReceipt": 0,
              "scope": {"environment": "synthetic", "conversationId": CONV, "turnId": "turn-1",
                        "readAt": datetime.now(timezone.utc).isoformat(), "cached": False}}
    line = render_goal_progress({"success": True, "tool": "assistant_objective_progress", "result": result,
                                 "data": result}, conversation_id=CONV)
    assert line is not None
    return line


@pytest.mark.parametrize(("unit", "current", "target", "said"), [
    ("minutes", 1, 30, "stands at 1 minute, against a target of 30 minutes."),
    ("minutes", 42.5, None, "stands at 42.5 minutes."),
    ("days", 2, 1, "stands at 2 days, against a target of 1 day."),
    ("count", 7, 10, "stands at 7, against a target of 10."),
])
def test_the_unit_comes_only_from_cores_metric_entry(unit, current, target, said):
    line = _spoken_with("mttr", current, target, [{"metricKey": "mttr", "value": current, "unit": unit}])
    assert line.endswith(said), line


def test_no_unit_is_said_without_cores_entry_for_this_metric():
    assert _spoken_with("mttr", 7, 10, []).endswith("stands at 7, against a target of 10.")
    other = [{"metricKey": "sla_compliance", "value": 7, "unit": "percent"}]
    assert _spoken_with("mttr", 7, 10, other).endswith("stands at 7, against a target of 10.")
