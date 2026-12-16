"""Counterfactual capability scenarios for the canonical objective planner.

Each scenario removes a currently selected dependency from the observed context
and re-runs the existing resolver. It never calls providers, alters policy,
executes a Play, or projects a business outcome.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

MAX_PROVIDER_SCENARIOS = 12


def _ready_primary(resources: list[dict[str, Any]]) -> set[str]:
    return {r["playKey"] for r in resources if r.get("movesPrimary") and r.get("status") == "ready"}


def _selected_bindings(resource: dict[str, Any]) -> dict[str, tuple[str, str | None]]:
    return {str(g["capability"]): (str(g["vendor"]), g.get("action"))
            for g in resource.get("capabilities") or [] if g.get("vendor") and g.get("capability")}


def _dependencies(resource: dict[str, Any]) -> set[str]:
    return ({v for v, _ in _selected_bindings(resource).values()}
            | {str(g["connected"]) for g in resource.get("connectorGroups") or [] if g.get("connected")})


def evaluate_scenarios(client: Any, org_id: str, contract: dict[str, Any], *,
                       context: dict[str, Any], resources: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare readiness under single-provider outages and approval deferral.

    Readiness is capability-level only; a replacement provider still requires
    installation, source verification, parameter binding and normal approval.
    """
    from app.services.objective_capability_composer import discover_resources

    baseline = _ready_primary(resources)
    ready_resources = {r["playKey"]: r for r in resources if r.get("status") == "ready"}
    dependent: dict[str, set[str]] = defaultdict(set)
    for key, item in ready_resources.items():
        for vendor in _dependencies(item):
            dependent[vendor].add(key)
    # Review direct-metric exposure first. The cap is explicit, never treated as
    # an exhaustive resilience result when there are more dependencies.
    vendors = sorted(dependent, key=lambda v: (-len(dependent[v] & baseline), -len(dependent[v]), v))
    cases = []
    for vendor in vendors[:MAX_PROVIDER_SCENARIOS]:
        hypothetical = {**context, "connected": [v for v in context["connected"] if v != vendor],
                        "webResearch": bool(context.get("webResearch")) and vendor != "gravitre"}
        alternate = discover_resources(client, org_id, contract, context=hypothetical)
        by_key = {r["playKey"]: r for r in alternate}
        retained = _ready_primary(alternate)
        lost = sorted(baseline - retained)
        replacements = []
        for key in sorted(dependent[vendor]):
            item = by_key.get(key)
            if not item or item.get("status") != "ready":
                continue
            before = _selected_bindings(ready_resources[key])
            after = _selected_bindings(item)
            # Binding changes are suggestions, not substitutions into a sealed run.
            if before != after:
                replacements.append({"playKey": key, "capabilityVendors": {k: v for k, (v, _) in after.items()},
                                     "capabilityActions": {k: a for k, (_, a) in after.items() if a}})
        cases.append({"provider": vendor, "exposedPlays": sorted(dependent[vendor]),
                      "lostReadyPrimaryPlays": lost, "remainingReadyPrimaryPlays": sorted(retained),
                      "allPrimaryPathsLost": bool(baseline and not retained),
                      "alternativeBindings": replacements})
    always, policy = set(), set()
    for key, item in ready_resources.items():
        gates = {a.get("approval") for a in item.get("approvals") or []}
        if "always" in gates:
            always.add(key)
        elif gates:  # a policy-controlled operation is not proof of approval-free execution
            policy.add(key)
    return {
        "decisionAuthority": "review_only",
        "baselineReadyPrimaryPlays": sorted(baseline),
        "providerOutages": cases,
        "untestedProviders": vendors[MAX_PROVIDER_SCENARIOS:],
        "approvalDeferral": {"alwaysApprovalPlays": sorted(always), "policyReviewPlays": sorted(policy),
                             "primaryPlaysWithKnownMandatoryApproval": sorted(baseline & always)},
        "businessOutcomeForecast": None,
        "limitations": "Single-provider removal from the observed planning context only. Capability readiness is not execution permission or an outcome forecast.",
    }
