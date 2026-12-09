"""Phase 3 — find real conflicts between sources, resolve them or say so.

Before this, when org RAG said one thing and a Knowledge Fabric pack said
another, both went into the prompt as undifferentiated excerpts and the model
picked — silently, with no record that a conflict existed. That is the failure
mode this program keeps finding in other forms: an answer presented at full
confidence over evidence that did not agree with itself.

Resolution uses only signals that already exist and are already populated:

  ``authority_score``  registry-backed source authority (knowledge_fabric)
  ``effective_at`` / ``valid_from`` / ``valid_until``  temporal applicability
  ``superseded_at`` / ``superseded_by``  explicit supersession
  ``kind``  org-private evidence outranks general knowledge for org-specific
            questions, since a customer's own record is the authority on itself

When those signals cannot separate the claims, the conflict is surfaced to the
user rather than resolved. Guessing and calling it an answer is the thing being
prevented, so an unresolved conflict is a valid, reportable outcome.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from math import isfinite
from typing import Any

from app.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)

# Org-private evidence wins on org-specific questions; platform packs win on
# general regulatory questions. Used only to break ties the dated/authority
# signals could not.
_ORG_PRIVATE_KINDS = frozenset({"knowledge", "memory", "hybrid_memory", "graph"})
_GENERAL_KINDS = frozenset({"knowledge_pack", "internet", "intelligence_pack"})

_MAX_SHOWN_SOURCES = 8
_DATE_ONLY = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_START_KEYS = ("effective_at", "valid_from")
_DATE_KEYS = (*_START_KEYS, "last_updated", "published_at")
_WINDOW_KEYS = (*_START_KEYS, "valid_until", "superseded_at")


@dataclass
class Contradiction:
    subject: str
    claims: list[dict[str, Any]] = field(default_factory=list)
    resolution: str = "unresolved"
    winner_index: int | None = None
    rationale: str = ""
    # Internal prompt context only; public evidence keeps its existing shape.
    _excluded: set[int] = field(default_factory=set, init=False, repr=False, compare=False)
    _window_applied_at: datetime | None = field(default=None, init=False, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "subject": self.subject[:200],
            "resolution": self.resolution,
            "winner_index": self.winner_index,
            "rationale": self.rationale[:400],
            "claims": [
                {
                    "index": c.get("index"),
                    "kind": c.get("kind"),
                    "source": str(c.get("source") or c.get("citation") or "")[:120],
                    "claim": str(c.get("claim") or "")[:240],
                    "authority_score": c.get("authority_score"),
                    "as_of": c.get("as_of"),
                    "superseded": _is_superseded(c, self._window_applied_at or datetime.now(UTC)),
                }
                for c in self.claims[:4]
            ],
        }


def _as_of(row: dict[str, Any]) -> str | None:
    for key in _DATE_KEYS:
        value = row.get(key)
        if value:
            return str(value)
    return None


def _effective_date(value: Any) -> tuple[str, date | datetime] | None:
    """Compare like precision only; never infer a timezone or order strings."""
    if not isinstance(value, str):
        return None
    try:
        if _DATE_ONLY.fullmatch(value):
            return ("date", date.fromisoformat(value))
        stamp = datetime.fromisoformat(value)
        if stamp.utcoffset() is not None:
            return ("instant", stamp.astimezone(UTC))
    except (ValueError, OverflowError):
        pass
    return None


def _cutoff(value: tuple[str, date | datetime], when: datetime) -> date | datetime:
    return when.date() if value[0] == "date" else when


def _is_superseded(claim: dict[str, Any], when: datetime) -> bool:
    if claim.get("superseded_at") is not None:
        stamped = _effective_date(claim["superseded_at"])
        # A dated replacement is not in force early, even when a successor
        # reference was populated during scheduling.
        return bool(stamped and stamped[1] <= _cutoff(stamped, when))
    return bool(claim.get("superseded") or claim.get("superseded_by"))


def _not_current(claim: dict[str, Any], when: datetime) -> bool:
    for key in _START_KEYS:
        stamped = _effective_date(claim.get(key))
        if stamped and stamped[1] > _cutoff(stamped, when):
            return True
    expiry = _effective_date(claim.get("valid_until"))
    if expiry:
        # Match Knowledge Fabric: valid_until is exclusive at either precision.
        return expiry[1] <= _cutoff(expiry, when)
    return False


def _rank_date(claim: dict[str, Any]) -> tuple[str, date | datetime] | None:
    # Older internal callers can still supply an already interpreted effective
    # date as as_of. Runtime retrieval carries the real keys; an update or
    # publication date may be shown but cannot bring a policy into force.
    if not any(key in claim for key in _START_KEYS):
        return _effective_date(claim.get("as_of"))
    dates = [_effective_date(claim[key]) for key in _START_KEYS if claim.get(key) is not None]
    if not dates or any(value is None for value in dates) or len({value[0] for value in dates if value}) != 1:
        return None
    return max((value for value in dates if value), key=lambda value: value[1])


# Authority is decisive only when the gap is real rather than ranking noise.
# Expressed in normalized 0..1 space — see _authority for why that matters.
AUTHORITY_DECISIVE_GAP = 0.10


def _authority(row: dict[str, Any]) -> float | None:
    """Authority normalized to 0..1.

    Two scales are live in this codebase: knowledge_fabric stores chunk and
    source ``authority_score`` in 0..1 (real corpus rows read 0.97), while
    ``research_manager._KIND_AUTHORITY`` ranks source *kinds* on 0..100. A
    threshold written for one silently never fires on the other, which is
    exactly what happened here: a 10-point gap is unreachable when every real
    value sits below 1.0, so the authority rung was dead on real data and only
    looked alive under synthetic scores.
    """
    value = row.get("authority_score")
    if value is None or isinstance(value, bool):
        return None
    try:
        score = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not isfinite(score) or not 0 <= score <= 100:
        return None
    return score / 100.0 if score > 1.0 else score


def _is_org_specific(query: str) -> bool:
    return bool(
        re.search(
            r"\b(our|we|us|my|company'?s|internal|policy|handbook|team)\b", query or "", re.I
        )
    )


def resolve_contradiction(
    contradiction: Contradiction,
    *,
    query: str = "",
    evaluated_at: datetime | None = None,
) -> Contradiction:
    """Reconcile evidence at a trusted point in time, not a date parsed from prose."""
    claims = contradiction.claims
    contradiction.winner_index = None
    contradiction._excluded.clear()
    contradiction._window_applied_at = None
    if evaluated_at is not None and (
        not isinstance(evaluated_at, datetime) or evaluated_at.utcoffset() is None
    ):
        contradiction.resolution = "unresolved"
        contradiction.rationale = "the evidence evaluation time is not an unambiguous instant"
        return contradiction
    when = evaluated_at.astimezone(UTC) if evaluated_at is not None else datetime.now(UTC)
    temporal = any(any(c.get(key) is not None for key in _WINDOW_KEYS) for c in claims)
    if temporal or evaluated_at is not None:
        contradiction._window_applied_at = when
    if len(claims) < 2:
        contradiction.resolution = "not_a_conflict"
        contradiction.rationale = "fewer than two claims"
        return contradiction

    # 1. Explicit supersession is the strongest signal available: the corpus
    #    itself says one document replaced the other.
    superseded = [c for c in claims if _is_superseded(c, when)]
    in_window = [c for c in claims if c not in superseded and not _not_current(c, when)]
    contradiction._excluded = {
        c["index"] for c in claims if c not in in_window and type(c.get("index")) is int
    }
    if not in_window:
        contradiction.resolution = "unresolved"
        contradiction.rationale = (
            "all conflicting sources are marked superseded" if len(superseded) == len(claims)
            else "no conflicting source is applicable at the evaluated time"
        )
        return contradiction
    # Missing metadata still follows the legacy authority ladder. Malformed
    # explicit applicability is different: don't silently treat it as current.
    if any(
        c.get(key) is not None and _effective_date(c[key]) is None
        for c in in_window for key in _WINDOW_KEYS
    ):
        contradiction.resolution = "unresolved"
        contradiction.rationale = "a conflicting source has an invalid or ambiguous applicability date"
        return contradiction
    if len(in_window) == 1 and len(in_window) < len(claims):
        winner = in_window[0]
        contradiction.winner_index = winner.get("index")
        if len(superseded) == len(claims) - 1:
            contradiction.resolution = "resolved_supersession"
            contradiction.rationale = (
                f"{len(superseded)} conflicting claim(s) come from documents marked "
                f"superseded; kept the live source "
                f"{str(winner.get('source') or winner.get('kind'))!r}"
            )
        else:
            contradiction.resolution = "resolved_freshness"
            contradiction.rationale = "the other sources are not applicable at the evaluated time"
        return contradiction
    # Multiple applicable claims remain contenders.
    claims = in_window

    # 2. Effective dating can decide only with complete comparable dates and
    #    a uniquely newest claim. A tie never chooses by input order.
    dated = [(c, _rank_date(c)) for c in claims]
    if all(value is not None for _, value in dated) and len({value[0] for _, value in dated}) == 1:
        newest = max(value[1] for _, value in dated)
        latest = [c for c, value in dated if value[1] == newest]
        if len(latest) == 1:
            winner = latest[0]
            loser_dates = sorted(value[1].isoformat() for c, value in dated if c is not winner)
            contradiction.resolution = "resolved_freshness"
            contradiction.winner_index = winner.get("index")
            contradiction.rationale = (
                f"most recent effective date {newest.isoformat()} beats {', '.join(loser_dates)}"
            )
            return contradiction
        claims = latest

    # 3. Source authority, when the gap is real rather than noise.
    scored = [(c, _authority(c)) for c in claims]
    with_scores = [(c, s) for c, s in scored if s is not None]
    if len(with_scores) == len(claims) and len(with_scores) > 1:
        with_scores.sort(key=lambda pair: pair[1], reverse=True)
        top, top_score = with_scores[0]
        _, second_score = with_scores[1]
        if top_score - second_score >= AUTHORITY_DECISIVE_GAP:
            contradiction.resolution = "resolved_authority"
            contradiction.winner_index = top.get("index")
            contradiction.rationale = (
                f"authority {top_score:.2f} vs {second_score:.2f} (normalized) — "
                f"kept the higher-authority source"
            )
            return contradiction

    # 4. Org-specific question: the customer's own record is authoritative about
    #    the customer. Only applied when the question is clearly about them.
    if _is_org_specific(query):
        org_claims = [c for c in claims if str(c.get("kind") or "") in _ORG_PRIVATE_KINDS]
        general = [c for c in claims if str(c.get("kind") or "") in _GENERAL_KINDS]
        if len(org_claims) == 1 and len(general) == len(claims) - 1:
            winner = org_claims[0]
            contradiction.resolution = "resolved_org_precedence"
            contradiction.winner_index = winner.get("index")
            contradiction.rationale = (
                "question is about this organization, so its own record takes "
                "precedence over general knowledge"
            )
            return contradiction

    contradiction.resolution = "unresolved"
    contradiction.rationale = (
        "no unique winner among the remaining claims from supersession, "
        "comparable dates, authority, or organizational precedence"
    )
    return contradiction


async def detect_contradictions(
    *,
    query: str,
    rows: list[dict[str, Any]],
    settings: Settings | None = None,
    org_id: str | None = None,
    routing_tier: str = "multi_step",
    evaluated_at: datetime | None = None,
) -> list[Contradiction]:
    """Ask for genuine factual conflicts only — not tone or phrasing differences."""
    usable = [
        r
        for r in (rows or [])
        if isinstance(r, dict) and str(r.get("content") or "").strip()
    ][:_MAX_SHOWN_SOURCES]
    if len(usable) < 2:
        return []

    excerpts: list[str] = []
    lines: list[str] = []
    for index, row in enumerate(usable):
        label = str(row.get("citation") or row.get("source") or row.get("kind") or "source")
        body = " ".join(str(row.get("content") or "").split())[:420]
        excerpts.append(body)
        lines.append(f"[{index}] ({row.get('kind') or 'source'} — {label[:70]})\n{body}")

    prompt = (
        "Compare these retrieved sources for GENUINE factual contradictions on the "
        "same specific point — a different number, date, rule, status, or "
        "requirement for the same subject.\n"
        "Do NOT report: different wording for the same fact, different level of "
        "detail, different topics, or one source simply being silent.\n\n"
        f"Question being answered:\n{(query or '')[:800]}\n\n"
        f"Sources:\n" + "\n\n".join(lines) + "\n\n"
        'Return JSON only: {"contradictions": [{"subject": str, '
        '"claims": [{"index": int, "claim": str}]}]}. '
        "Empty list if the sources genuinely agree. Each contradiction must cite "
        "at least two source indexes. Each claim must be an exact, contiguous quote "
        "from that indexed excerpt, at most 300 characters. Include enough words "
        "to preserve qualifiers, dates, units and negation. Do not paraphrase."
    )

    try:
        from app.services.assistant_routing_tier import model_for_routing_phase
        from app.services.model_router import TaskType, get_model_router

        router = get_model_router()
        response = await router.complete(
            TaskType.SUMMARIZATION,
            prompt,
            org_id=org_id,
            model_override=model_for_routing_phase("verification", routing_tier),
            max_tokens=420,
        )
        raw = str(response.content or "").strip()
        match = _JSON_BLOCK.search(raw)
        if not match:
            return []
        parsed = json.loads(match.group(0))
    except Exception as exc:  # noqa: BLE001
        logger.warning("contradiction_detect_failed org_id=%s error_type=%s", org_id, type(exc).__name__)
        return []

    when = evaluated_at if evaluated_at is not None else datetime.now(UTC)
    found: list[Contradiction] = []
    items = parsed.get("contradictions") if isinstance(parsed, dict) else None
    for item in items[:4] if isinstance(items, list) else ():
        if not isinstance(item, dict):
            continue
        raw_claims = item.get("claims")
        if not isinstance(raw_claims, list) or not 2 <= len(raw_claims) <= len(usable):
            continue
        claims: list[dict[str, Any]] = []
        seen: set[int] = set()
        for claim in raw_claims:
            index = claim.get("index") if isinstance(claim, dict) else None
            if type(index) is not int or not 0 <= index < len(usable) or index in seen:
                break
            quoted = claim.get("claim")
            quote = " ".join(quoted.split()) if isinstance(quoted, str) else ""
            if not quote or len(quote) > 300:
                break
            # An index is a pointer, not proof that the assessor read this fact.
            # Bind quotes to the same bounded text sent to the assessor; word
            # boundaries prevent treating part of a token/number as the quote.
            pattern = (r"(?<!\w)" if re.match(r"\w", quote[0]) else "") + re.escape(quote)
            if re.match(r"\w", quote[-1]):
                pattern += r"(?!\w)"
            if not re.search(pattern, excerpts[index]):
                break
            seen.add(index)
            row = usable[index]
            claims.append(
                {
                    "index": index,
                    "claim": quote,
                    "kind": row.get("kind"),
                    "source": row.get("source") or row.get("citation"),
                    "citation": row.get("citation"),
                    "authority_score": _authority(row),
                    "as_of": _as_of(row),
                    **{key: row.get(key) for key in (*_WINDOW_KEYS, "superseded_by")},
                }
            )
        # Do not resolve an altered subset if a reference is invalid.
        if len(claims) != len(raw_claims) or len({claim["claim"].casefold() for claim in claims}) < 2:
            continue
        found.append(
            resolve_contradiction(
                Contradiction(subject=str(item.get("subject") or "")[:200], claims=claims),
                query=query,
                evaluated_at=when if evaluated_at is not None or any(
                    c.get(key) is not None for c in claims for key in _WINDOW_KEYS
                ) else None,
            )
        )
    return found


def format_contradiction_section(contradictions: list[Contradiction]) -> str:
    """Prompt block telling the model what conflicts, and what won, and why."""
    if not contradictions:
        return ""
    lines: list[str] = []
    for con in contradictions:
        if con.resolution.startswith("resolved"):
            winner = next(
                (c for c in con.claims if c.get("index") == con.winner_index), None
            )
            winner_label = str(
                (winner or {}).get("source") or (winner or {}).get("kind") or "the kept source"
            )
            lines.append(
                f"- CONFLICT on {con.subject or 'a retrieved fact'} — RESOLVED: use "
                f"{winner_label!r}. Reason: {con.rationale}. Do not repeat the "
                f"superseded or lower-authority version."
                + (
                    f" This preference is scoped to {con._window_applied_at.isoformat()}; "
                    "do not generalize it to a different historical or future period."
                    if con._window_applied_at is not None else ""
                )
            )
        else:
            live = [c for c in con.claims if c.get("index") not in con._excluded]
            claim_bits = "; ".join(
                f"{str(c.get('source') or c.get('kind'))!r} says {str(c.get('claim') or '')[:140]}"
                for c in (live or con.claims)[:3]
            )
            lines.append(
                f"- CONFLICT on {con.subject or 'a retrieved fact'} — UNRESOLVED: "
                f"{claim_bits}. Tell the user these sources disagree and what each "
                f"says. Do not silently pick one."
                + (
                    " None is applicable at the evaluated time; do not use them as current evidence."
                    if not live else (
                        " Some sources fall outside the evaluated time; do not use those as current evidence."
                        if con._excluded and con._window_applied_at is not None else ""
                    )
                )
            )
    return (
        "EVIDENCE CONFLICTS DETECTED ACROSS SOURCES (handle explicitly):\n"
        + "\n".join(lines)
    )
