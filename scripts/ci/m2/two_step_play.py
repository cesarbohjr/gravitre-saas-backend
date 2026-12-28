"""Test only: SLA Rescue as two steps, so a Goal's run can end partly done.

The approved status change comes first and a read of the ticket's activity second. Both are the published Play's own
steps, in this process's copy of the catalog. The Goal start, the sealed approval of one exact write, the connector
checks and the retry rules are the product's, unchanged. Nothing in the product can load this.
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
