"""Opt-in loopback public-research qualification. Does not accept business evidence."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

import httpx

_SAFE_TOPIC = re.compile(r"^[a-z][a-z0-9_ -]{0,47}$")
_SAFE_REF = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def qualified_reader(request):
    """Server-owned fixture endpoint, never an Objective or HTTP request field."""
    value = getattr(request.app.state, "objective_market_fixture_origin", None)
    if not isinstance(value, str) or not value:
        return None
    try:
        u = urlsplit(value)
        if (u.scheme != "http" or u.hostname != "127.0.0.1" or not u.port or u.username or u.password
                or u.path not in ("", "/") or u.query or u.fragment
                or u.netloc != f"127.0.0.1:{u.port}" or u.port < 1024):
            return None
    except (TypeError, ValueError):
        return None
    endpoint = f"http://127.0.0.1:{u.port}/market/v1/search"

    def read(topic):
        with httpx.Client(timeout=2.0, trust_env=False, follow_redirects=False) as client:
            with client.stream("GET", endpoint, params={"q":topic}) as response:
                if response.status_code != 200:
                    raise ValueError("research fixture refused")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > 16384:
                        raise ValueError("research fixture response too large")
        import json
        return json.loads(body)

    return read


def observe_market_context(contract: dict[str, Any], read):
    """One question from a canonical catalog label; never forward prompt, account, or CRM rows."""
    from app.outcome_packs.registry import metric_definition

    info = metric_definition(str(contract.get("metricKey") or "")) or {}
    label = str(info.get("label") or "").strip().lower()
    if not _SAFE_TOPIC.fullmatch(label):
        return {"status":"not_run","reason":"no_registered_public_topic","sourceOfRecord":False}
    try:
        packet = read(label)
    except (TypeError, ValueError, httpx.HTTPError):
        return {"status":"unavailable","reason":"fixture_read_failed","sourceOfRecord":False}
    if not isinstance(packet, dict) or packet.get("source") != "SYNTHETIC stand-in market source":
        return {"status":"unavailable","reason":"unqualified_evidence_source","sourceOfRecord":False}
    rows = packet.get("results")
    if not isinstance(rows, list):
        return {"status":"unavailable","reason":"invalid_research_shape","sourceOfRecord":False}
    refs = []
    for item in rows[:12]:
        if not isinstance(item, dict):
            continue
        ref, topic, fact = item.get("id"), item.get("topic"), item.get("fact")
        if (isinstance(ref,str) and isinstance(topic,str) and _SAFE_REF.fullmatch(ref)
                and _SAFE_TOPIC.fullmatch(topic) and ref not in {r["ref"] for r in refs}
                and isinstance(fact,str) and 12 <= len(fact) <= 240 and fact.startswith("SYNTHETIC: ")
                and fact.isprintable() and "<" not in fact and ">" not in fact):
            refs.append({"ref":ref,"topic":topic,"observation":fact,"notCausal":True})
        if len(refs)==3:
            break
    return {"status":"hypotheses_observed" if refs else "no_usable_hypotheses",
            "kind":"synthetic_public_research_fixture","sourceOfRecord":False,"hypotheses":refs}
