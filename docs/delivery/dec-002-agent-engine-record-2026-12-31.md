# DEC-002: the older agent engine (`ReActEngine`) · 2026-12-31

**Recommendation: keep it. Nothing is retired.** The final choice is Cesar's. This is the record DEC-002 asks for before any removal: who calls it, what the newer path doesn't do, how it asks for approval, what it records, and how to go back. Read from source on `b9f45171`.

Code: `backend/app/operators/react_engine.py`. It asks the model for the next step, runs one allowed tool, reads the result, and repeats up to a limit.

## Who calls it

| Caller | What for |
|---|---|
| `AgentIntelligence.execute_task` | Work an agent does without someone watching: agent jobs (`agent_jobs.py`, two places), hand-offs between agents (`handoff_service.py`), work shared among agents (`swarm_coordinator_service.py`), and an operator check (`routers/ops_internal.py`) |
| `AgentIntelligence.execute_task_streaming` | Chat, Voice and the browser extension, when the newer path hands a turn over |
| `routers/ops_internal.py` | Operator checks: two runs and three direct calls |

`resolve_permitted_tools`, in the same file, also decides which tools an agent may use for the newer path and for plans. Removing the file would remove that check too.

## What the newer path doesn't do

The newer path (`unified_turn_reasoning_service.py`) answers most Chat and Voice turns. It hands a turn over for one of five named reasons, saved with the turn (`ToolPathReason`): connection status, documents nobody searched, a chosen tool, several steps, or work in a connected app. The older engine alone has:

- the repeated choose, run, read loop, with a step limit
- live tool progress on the screen
- several independent reads at once
- unattended agent work: the newer path has no version of it

With `UNIFIED_TURN_LIVE_ENABLED` off, the older engine answers every turn. It is therefore also the way back from the newer path.

## Approvals

Every tool call goes through `_execute_tool_call`, in this order: the tool is on this agent's allowed list; shared work still has its permission; a change needs approval; the worker still owns the run; the person hasn't stopped it; the run was approved, and for these exact arguments. The change itself goes through the shared tool registry like any other.

| Rule | Tests (`backend/tests`) |
|---|---|
| A change waits for approval; a read doesn't | `services/test_react_write_gate.py` |
| Every catalogued change counts as a change | `services/test_react_write_gate_catalog_authority.py` |
| Only the approved arguments reach the app | `services/test_react_canvas_write_gate.py` |
| Withdrawn permission or a cancelled task stops it | `services/test_react_autonomous_admission_integration.py`, `services/test_react_bounded_loop_dispatch_gate.py` |
| A tool that isn't allowed is refused | `operators/test_react_engine.py` |

All of them ran and passed in the backend regression on `b9f45171` ([52887068752](https://github.com/cesarbohjr/gravitre-saas-backend/actions/runs/52887068752)).

## What it records

One `agent.react.iteration` audit event per step: the tool, its arguments, a shortened result, any error and whether it worked. Proof: `test_run_writes_audit_event_per_iteration`. Changes also leave the shared receipt.

## Going back

Nothing was removed, so there is nothing to undo. A removal would need, first: each caller above moved and tested, unattended work included; tool permission moved out of the file; the same approval and audit tests passing on the replacement; and another way back from the newer path.

## Not established

How often real use reaches it. The hand-over reason is saved, so one week after deployment answers that (checklist A8).
