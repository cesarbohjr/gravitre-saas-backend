"""Test only: SLA Rescue as two steps, so a Goal's run can end partly done.

The approved status change comes first and a read of the ticket's activity second. Both are the published Play's own
steps, in this process's copy of the catalog. The product's code is unchanged, but its one-exact-write rule compares a
run with the catalog's SLA Rescue, and that is what changes here. So this proves the Goal, the engine, the retry and the
surfaces for a two-step Play. It doesn't show that the published Play can end this way: there the change is the last step.
Nothing in the product can load this.
"""
from __future__ import annotations


def install() -> None:
    from app.marketplace.marketplace3 import msp_service_desk as desk

    build = desk.build_msp_service_desk_outcome_pack_config

    def two_steps(**kw) -> dict:
        config = build(**kw)
        if not kw.get("capability_bound"):
            rescue = next(p for p in config["plays"] if p["key"] == "sla-rescue")
            _context, activity, analysis, change = rescue["workflow_steps"]
            # Installing the analysis step is what adds the Service Coordinator, whose Chat the journey uses.
            activity["metadata"] = {**(activity.get("metadata") or {}), "next_agent_seed": analysis["metadata"]["agent_seed"]}
            rescue["workflow_steps"] = [change, activity]
        return config

    desk.build_msp_service_desk_outcome_pack_config = two_steps
