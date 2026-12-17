"""Authorized outside research in the planning evidence packet (D03).

Planning already reads the metric's system of record (D02). This adds public
research to the same packet, kept separate from the facts:

- It runs only when both are true: the org has research available
  (``context["webResearch"]``), and the caller passes a reader. Production
  callers pass no reader yet, so no live provider is called at planning time
  until that wiring is separately authorized. Tests use a deterministic fixture
  reader.
- Findings are leads to check. They are never facts, never counted toward the
  metric, and never change the baseline, target or ranking.
- Only a title, URL, domain, date and a short snippet are kept. Nothing is
  stored beyond the brief that carries them.
- It never raises: a failed or empty read becomes a status plus an unknown.
"""
from __future__ import annotations

from typing import Any, Callable
from urllib.parse import urlparse

ResearchReader = Callable[[str, int], dict[str, Any]]

MAX_FINDINGS = 5
SNIPPET_CHARS = 200


def research_query(contract: dict[str, Any]) -> str:
    """A query built from the contract's own fields; no prompt-specific wording."""
    from app.services.objective_capability_composer import describe_constraints

    label = str(contract.get("metricLabel") or contract.get("metricKey") or "").strip().lower()
    who = describe_constraints(contract.get("constraints"))
    direction = "reduce" if contract.get("direction") == "decrease" else "increase"
    parts = [f"how to {direction} {label}".strip(), who or "", "benchmarks"]
    return " ".join(p for p in parts if p).strip()[:300]


def _domain(url: str) -> str:
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return ""
    return host.removeprefix("www.")


def _finding(row: Any) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    url = str(row.get("url") or row.get("link") or "").strip()
    title = str(row.get("title") or "").strip()
    if not url.startswith(("http://", "https://")) or not title:
        return None
    snippet = str(row.get("snippet") or row.get("content") or "").strip()
    return {
        "title": title[:160],
        "url": url[:500],
        "domain": _domain(url),
        "publishedAt": row.get("published_date") or row.get("publishedAt") or row.get("date"),
        "snippet": snippet[:SNIPPET_CHARS],
        "kind": "external_lead",
        "sourceOfRecord": False,
    }


def external_research(
    contract: dict[str, Any], *, authorized: bool, research_reader: ResearchReader | None = None
) -> dict[str, Any]:
    query = research_query(contract)
    base = {"query": query, "findings": [], "sourceOfRecord": False, "unknowns": []}
    if research_reader is None:
        return {**base, "status": "not_requested"}
    if not authorized:
        return {**base, "status": "not_authorized",
                "unknowns": ["Outside research is not available for this workspace, so only your own data was used."]}
    try:
        payload = research_reader(query, MAX_FINDINGS) or {}
    except Exception:  # noqa: BLE001 - research is optional evidence; planning continues
        return {**base, "status": "read_failed", "unknowns": ["Outside research could not be read this time."]}
    if not isinstance(payload, dict):
        payload = {}
    findings: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in payload.get("results") or []:
        found = _finding(row)
        if found is None or found["url"] in seen:
            continue
        seen.add(found["url"])
        findings.append(found)
        if len(findings) >= MAX_FINDINGS:
            break
    if not findings:
        status = "read_failed" if payload.get("error") else "empty"
        return {**base, "status": status, "unknowns": ["Outside research found nothing usable for this goal."]}
    return {**base, "status": "ok", "findings": findings}


def research_lines(packet: dict[str, Any] | None) -> list[str]:
    if not isinstance(packet, dict):
        return []
    if packet.get("status") == "ok":
        findings = packet.get("findings") or []
        named = "; ".join(f"{f['title']} ({f['domain']})" for f in findings[:2])
        return [f"Outside research (leads to check, not your results): {len(findings)} source(s), including {named}."]
    return [f"Unknown: {u}" for u in (packet.get("unknowns") or [])[:1]]
