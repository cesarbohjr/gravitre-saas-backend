"""Deterministic user-facing answers for connector connection/support questions.

Uses canonical org connector state from ``connector_availability_service`` —
not LLM inference from an illustrative slug list.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any

from app.capability_ontology.conversational_grace import vendor_display_label

# Mirrors clarification / channel-override resolution — extended with catalog vendors.
_IS_VENDOR_CONNECTED_RE = re.compile(
    r"(?i)^\s*(?:is|are|do\s+we\s+have|have\s+we\s+got)\s+"
    r"(?P<vendor>[\w][\w\s.&'-]{0,48}?)\s+"
    r"(?:connected|hooked\s+up|set\s+up|configured)\s*[.?!]*\s*$"
)
_CHECK_WHETHER_CONNECTED_RE = re.compile(
    r"(?i)^\s*(?:can|could|would)\s+you\s+(?:please\s+)?"
    r"(?:check|tell\s+me|see)\s+(?:if|whether)\s+"
    r"(?P<vendor>[\w][\w\s.&'-]{0,48}?)\s+"
    r"(?:is\s+)?(?:connected|hooked\s+up|set\s+up)\s*[.?!]*\s*$"
)
_STATUS_OF_VENDOR_RE = re.compile(
    r"(?i)^\s*(?:what(?:'s|\s+is)\s+(?:the\s+)?(?:connection\s+)?status\s+of|"
    r"(?:what(?:'s|\s+is)\s+)?(?:the\s+)?status\s+of)\s+"
    r"(?P<vendor>[\w][\w\s.&'-]{0,48}?)\s*[.?!]*\s*$"
)
_SUPPORT_QUESTION_RE = re.compile(
    r"(?i)\b(?:does\s+gravitre\s+support|do\s+you\s+support|is\s+[\w\s.&'-]{1,48}\s+supported)\b"
)
_LIST_CONNECTED_RE = re.compile(
    r"(?i)\b(?:what|which)\s+(?:connectors?|integrations?)\b.{0,40}\b"
    r"(?:connected|have|currently\s+have)\b"
    r"|"
    r"\b(?:what|which)\s+(?:connectors?|integrations?)\s+(?:are|do\s+i\s+have)\s+connected\b"
    r"|"
    r"\bconnected\s+(?:connectors?|integrations?)\s+(?:for|in)\s+(?:this|my)\s+(?:org|organization|account)\b"
)
# The whole message, and nothing after it: a second request, or a question about which to choose, is not this one.
_LIST_WHOLE_RE = re.compile(
    r"(?i)\s*(?:please\s+)?(?:what|which|how\s+many|list|show)\s+(?:me\s+)?(?:(?:of\s+)?(?:all\s+)?(?:the|our|my)\s+)?(?:connectors?|integrations?)\s+"
    r"(?:(?:(?:that|which)\s+)?(?:are\s+)?(?:currently\s+)?(?:connected|working)(?:\s+(?:to|in|for)\s+(?:this|our|my|the)\s+(?:workspace|org|organization|account))?"
    r"|do\s+(?:we|i)\s+(?:currently\s+)?use)(?:\s+(?:right\s+)?now)?\s*[?.!]*\s*"
)


class ConnectorStatusQuestionKind(str, Enum):
    CONNECTION = "connection"
    SUPPORT = "support"
    LIST = "list"


class ConnectorConnectionState(str, Enum):
    CONNECTED_HEALTHY = "connected_healthy"
    CONNECTED_SYNCING = "connected_syncing"
    DEGRADED = "degraded"
    AUTH_EXPIRED = "auth_expired"
    NOT_CONNECTED = "not_connected"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ConnectorStatusQuestion:
    kind: ConnectorStatusQuestionKind
    vendor_slug: str | None = None
    category: str | None = None


@dataclass(frozen=True)
class ConnectorStatusAnswer:
    text: str
    kind: ConnectorStatusQuestionKind
    vendor_slug: str | None = None
    state: ConnectorConnectionState | None = None
    source: str = "connector_availability_service"
    # What getConnectorStatus returned (None when it failed): the scoped audit
    # records these so a probe can check the answer against its seed.
    returned_connector_types: tuple[str, ...] | None = None
    returned_connector_count: int | None = None


def _allowed_vendors() -> frozenset[str]:
    from app.routers.connectors import ALLOWED_CONNECTOR_VENDORS

    return ALLOWED_CONNECTOR_VENDORS


def _normalize_vendor(vendor: str) -> str:
    return str(vendor or "").strip().lower().replace(" ", "").replace("-", "")


def resolve_connector_slug_from_text(text: str) -> str | None:
    """Resolve a catalog vendor slug from user text (aliases + word-boundary match)."""
    from app.services.connector_semantic_registry import resolve_connector_slug_from_text as registry_resolve

    slug = registry_resolve(text)
    if slug:
        return slug

    match = _IS_VENDOR_CONNECTED_RE.match((text or "").strip())
    if match:
        return _slug_from_vendor_token(str(match.group("vendor") or ""))
    broad = re.search(
        r"(?i)\b(?:is|are|do\s+we\s+have|have\s+we\s+got)\s+"
        r"(?P<vendor>[\w][\w \t.&'-]{0,48}?)\s+(?:connected|hooked\s+up)\b",
        text or "",
    )
    if broad:
        return _slug_from_vendor_token(str(broad.group("vendor") or ""))
    return None


def _slug_from_vendor_token(token: str) -> str | None:
    from app.services.gravitre_voice import _resolve_integration_token

    cleaned = str(token or "").strip()
    if not cleaned:
        return None
    slug = _resolve_integration_token(cleaned)
    if slug:
        return slug
    normalized = _normalize_vendor(cleaned)
    return normalized or None


def _is_short_connector_status_utterance(text: str) -> bool:
    """Status questions are single-line asks — not clauses inside operator briefs."""
    stripped = (text or "").strip()
    if not stripped or "\n" in stripped:
        return False
    return len(stripped) <= 160


def parse_connector_status_question(message: str, history: list[dict[str, Any]] | None = None) -> ConnectorStatusQuestion | None:
    text = (message or "").strip()
    if not text or not _is_short_connector_status_utterance(text):
        return None
    from app.services.connector_discovery_context import connector_inventory_intent

    inventory = connector_inventory_intent(text, history)
    if inventory is not None:
        return ConnectorStatusQuestion(kind=ConnectorStatusQuestionKind.LIST, category=inventory.category)
    if _LIST_CONNECTED_RE.search(text) or _LIST_WHOLE_RE.fullmatch(text):
        return ConnectorStatusQuestion(kind=ConnectorStatusQuestionKind.LIST)
    if _SUPPORT_QUESTION_RE.search(text):
        slug = resolve_connector_slug_from_text(text)
        return ConnectorStatusQuestion(kind=ConnectorStatusQuestionKind.SUPPORT, vendor_slug=slug)
    if _IS_VENDOR_CONNECTED_RE.match(text):
        slug = resolve_connector_slug_from_text(text)
        return ConnectorStatusQuestion(kind=ConnectorStatusQuestionKind.CONNECTION, vendor_slug=slug)
    check = _CHECK_WHETHER_CONNECTED_RE.match(text)
    if check:
        slug = _slug_from_vendor_token(str(check.group("vendor") or "")) or resolve_connector_slug_from_text(text)
        if slug:
            return ConnectorStatusQuestion(kind=ConnectorStatusQuestionKind.CONNECTION, vendor_slug=slug)
    status_of = _STATUS_OF_VENDOR_RE.match(text)
    if status_of:
        slug = _slug_from_vendor_token(str(status_of.group("vendor") or "")) or resolve_connector_slug_from_text(text)
        if slug:
            return ConnectorStatusQuestion(kind=ConnectorStatusQuestionKind.CONNECTION, vendor_slug=slug)
    if re.search(
        r"(?i)\b(?:is|are|do\s+we\s+have|have\s+we\s+got)\s+"
        r"[\w][\w \t.&'-]{0,48}\s+(?:connected|hooked\s+up)\b",
        text,
    ):
        slug = resolve_connector_slug_from_text(text)
        if slug:
            return ConnectorStatusQuestion(kind=ConnectorStatusQuestionKind.CONNECTION, vendor_slug=slug)
    return None


def is_connector_status_question(message: str) -> bool:
    return parse_connector_status_question(message) is not None


def _vendor_is_supported(slug: str | None) -> bool:
    if not slug:
        return False
    return _normalize_vendor(slug) in {_normalize_vendor(v) for v in _allowed_vendors()}


def _classify_connection_state(availability: dict[str, Any] | None) -> ConnectorConnectionState:
    if not availability:
        return ConnectorConnectionState.NOT_CONNECTED
    auth = str(availability.get("auth_status") or "").strip().lower()
    reason = str(availability.get("blocking_reason") or "").strip().lower()
    display = str(availability.get("display_status") or "").strip().lower()
    if auth == "auth_expired" or reason == "token_expired":
        return ConnectorConnectionState.AUTH_EXPIRED
    if availability.get("execution_available"):
        if display == "syncing":
            return ConnectorConnectionState.CONNECTED_SYNCING
        return ConnectorConnectionState.CONNECTED_HEALTHY
    if display == "error" or str(availability.get("health_status") or "").lower() == "error":
        return ConnectorConnectionState.DEGRADED
    if reason in {"missing_scope", "unsupported_action", "misconfigured", "unreachable"}:
        return ConnectorConnectionState.DEGRADED
    if auth in {"pending_auth", "pending_property", "pending_site", "pending_customer"}:
        return ConnectorConnectionState.NOT_CONNECTED
    if availability.get("connected"):
        return ConnectorConnectionState.DEGRADED
    return ConnectorConnectionState.NOT_CONNECTED


def _offer_connect_phrase(label: str) -> str:
    return f" If you'd like, I can help you connect {label}."


def format_connection_answer(
    *,
    vendor_slug: str,
    state: ConnectorConnectionState,
    supported: bool,
) -> str:
    label = vendor_display_label(vendor_slug)
    if state == ConnectorConnectionState.UNKNOWN:
        return f"I couldn't verify {label}'s connection status right now."
    if not supported:
        return f"No. Gravitre doesn't currently support a {label} connector."
    if state == ConnectorConnectionState.CONNECTED_HEALTHY:
        return f"Yes, {label} is connected and healthy."
    if state == ConnectorConnectionState.CONNECTED_SYNCING:
        return f"Yes, {label} is connected and syncing."
    if state == ConnectorConnectionState.DEGRADED:
        return f"{label} is connected, but the connection needs attention."
    if state == ConnectorConnectionState.AUTH_EXPIRED:
        return f"{label} is configured, but its authentication has expired."
    return f"No, {label} isn't connected to your Gravitre account.{_offer_connect_phrase(label)}"


def format_support_answer(*, vendor_slug: str, supported: bool, state: ConnectorConnectionState) -> str:
    label = vendor_display_label(vendor_slug)
    if not supported:
        return f"No. Gravitre doesn't currently support a {label} connector."
    if state in {
        ConnectorConnectionState.CONNECTED_HEALTHY,
        ConnectorConnectionState.CONNECTED_SYNCING,
    }:
        return f"Yes, Gravitre supports {label}, and it's connected to your account."
    if state == ConnectorConnectionState.DEGRADED:
        return (
            f"Yes, Gravitre supports {label}. It's connected to your account, "
            "but the connection needs attention."
        )
    if state == ConnectorConnectionState.AUTH_EXPIRED:
        return (
            f"Yes, Gravitre supports {label}. It's configured on your account, "
            "but authentication has expired."
        )
    return (
        f"Yes. {label} is available as an integration, but it isn't connected to your account."
        f"{_offer_connect_phrase(label)}"
    )


def format_connected_list_answer(
    connectors: list[dict[str, Any]] | None,
    *,
    connected_slugs: list[str] | None = None,
) -> str:
    """Name only connectors the live status check marked executable.

    ``connected_slugs`` is ignored. A routing snapshot is not a status check.
    Retrieval A on 2026-09-21 answered "You have Apollo, Google Ads, Google
    Search Console, and Hubspot connected." from that snapshot with no
    getConnectorStatus call.
    """
    del connected_slugs
    labels: list[str] = []
    if connectors:
        for row in connectors:
            if not row.get("execution_available"):
                continue
            vendor = str(row.get("vendor") or "").strip()
            if vendor:
                labels.append(vendor_display_label(vendor))
    labels = sorted({label for label in labels if label})
    if not labels:
        if connectors:
            return "Your configured connectors aren't currently verified as ready to use. Check their authentication and permissions on the Connectors page."
        return "You don't have any connectors connected to this Gravitre account yet."
    if len(labels) == 1:
        return f"You have {labels[0]} connected."
    joined = ", ".join(labels[:-1]) + f", and {labels[-1]}"
    return f"You have {joined} connected."


def format_email_inventory_answer(connectors: list[dict[str, Any]], *, include_alternatives: bool = False) -> str:
    """Inventory from verified rows; catalog membership never proves mail scopes."""
    from app.capability_ontology.registry import get_capability
    from app.services.connector_semantic_registry import resolve_connector_slug_from_text as canonical_slug

    capability = get_capability("email.send")
    vendors = {canonical_slug(binding.vendor) or binding.vendor for binding in capability.bindings} if capability else set()
    rows = [row for row in connectors if (canonical_slug(str(row.get("vendor") or "")) or row.get("vendor")) in vendors]

    def label(slug: str) -> str:
        return "Microsoft 365 (Outlook)" if slug == "microsoft365" else vendor_display_label(slug)

    if not rows:
        supported = {canonical_slug(slug) or slug for slug in _allowed_vendors()}
        alternatives = sorted(label(slug) for slug in vendors & supported)
        text = "I didn't find a configured email connector in this workspace."
        if alternatives:
            text += " Supported email options include " + ", ".join(alternatives) + ". You can review them on the Connectors page."
        return text
    descriptions = []
    for row in rows:
        slug = canonical_slug(str(row.get("vendor") or "")) or str(row.get("vendor") or "")
        state = _classify_connection_state(row)
        reason = str(row.get("blocking_reason") or "")
        if state in {ConnectorConnectionState.CONNECTED_HEALTHY, ConnectorConnectionState.CONNECTED_SYNCING}:
            status = "connected"
        elif reason == "missing_scope":
            status = "configured but needs additional permissions"
        elif state == ConnectorConnectionState.AUTH_EXPIRED:
            status = "configured but needs reconnection"
        else:
            status = "configured but not verified as ready to use"
        description = f"{label(slug)} is {status}."
        if description not in descriptions:
            descriptions.append(description)
    count = "one" if len(descriptions) == 1 else str(len(descriptions))
    noun = "service" if len(descriptions) == 1 else "services"
    text = f"I found {count} configured email {noun}. " + " ".join(descriptions)
    text += " Email-specific permissions still need checking before reading or sending messages."
    if include_alternatives:
        installed = {canonical_slug(str(row.get("vendor") or "")) or row.get("vendor") for row in rows}
        supported = {canonical_slug(slug) or slug for slug in _allowed_vendors()}
        alternatives = sorted(label(slug) for slug in (vendors & supported) - installed)
        if alternatives:
            text += " Other supported options include " + ", ".join(alternatives) + "; these are catalog options, not additional connected accounts."
    return text


def _rows_from_get_connector_status(
    *,
    org_id: str,
    settings: Any,
    environment_name: str,
) -> tuple[list[dict[str, Any]] | None, bool]:
    """Same function the getConnectorStatus tool runs (force_live=True inside)."""
    from app.services.assistant_tools import tool_connector_status

    try:
        payload = tool_connector_status(
            org_id,
            settings,
            environment_name=environment_name,
        )
    except Exception:  # noqa: BLE001
        return None, True
    if not isinstance(payload, dict) or payload.get("error"):
        return None, True
    rows = payload.get("connectors")
    if not isinstance(rows, list):
        return None, True
    return rows, False


def answer_connector_status_question(
    message: str,
    *,
    client: Any,
    org_id: str,
    settings: Any,
    connected_integrations: list[str] | None = None,
    environment_name: str = "production",
    conversation_history: list[dict[str, Any]] | None = None,
) -> ConnectorStatusAnswer | None:
    """Return a deterministic answer when the message is a connector status question.

    Named connection claims come only from ``tool_connector_status``
    (getConnectorStatus, force_live=True). ``connected_integrations`` is a
    routing snapshot and is not evidence.
    """
    del connected_integrations
    del client
    parsed = parse_connector_status_question(message, conversation_history)
    if parsed is None:
        return None

    connectors, service_error = _rows_from_get_connector_status(
        org_id=org_id,
        settings=settings,
        environment_name=environment_name,
    )
    answer = _answer_from_rows(parsed, message, connectors, service_error)
    if answer is None or connectors is None:
        return answer
    return replace(
        answer,
        returned_connector_types=tuple(
            sorted({str(row.get("vendor") or "").strip().lower() for row in connectors if isinstance(row, dict)} - {""})
        ),
        returned_connector_count=len(connectors),
    )


def _answer_from_rows(
    parsed: ConnectorStatusQuestion,
    message: str,
    connectors: list[dict[str, Any]] | None,
    service_error: bool,
) -> ConnectorStatusAnswer | None:

    if parsed.kind == ConnectorStatusQuestionKind.LIST:
        if service_error:
            return ConnectorStatusAnswer(
                text="I couldn't verify your connected connectors right now.",
                kind=parsed.kind,
                state=ConnectorConnectionState.UNKNOWN,
                source="unverified",
            )
        if parsed.category == "email":
            return ConnectorStatusAnswer(
                text=format_email_inventory_answer(connectors or [], include_alternatives=bool(re.search(r"(?i)\bothers?\b", message))),
                kind=parsed.kind,
                source="getConnectorStatus",
            )
        executable = [row for row in (connectors or []) if row.get("execution_available")]
        return ConnectorStatusAnswer(
            text=format_connected_list_answer(connectors),
            kind=parsed.kind,
            state=ConnectorConnectionState.CONNECTED_HEALTHY if executable else None,
            source="getConnectorStatus",
        )

    slug = parsed.vendor_slug
    if not slug:
        return None

    supported = _vendor_is_supported(slug)
    availability: dict[str, Any] | None = None
    if connectors is not None:
        target = _normalize_vendor(slug)
        matches = [
            row
            for row in connectors
            if _normalize_vendor(str(row.get("vendor") or "")) == target
            or _normalize_vendor(str(row.get("vendor") or "")).replace("googleads", "google_ads") == target
        ]
        if matches:
            availability = max(matches, key=lambda row: bool(row.get("execution_available")))

    if service_error and availability is None:
        if supported:
            label = vendor_display_label(slug)
            return ConnectorStatusAnswer(
                text=f"I couldn't verify {label}'s connection status right now.",
                kind=parsed.kind,
                vendor_slug=slug,
                state=ConnectorConnectionState.UNKNOWN,
                source="unverified",
            )
        state = ConnectorConnectionState.UNSUPPORTED

    state = _classify_connection_state(availability)
    if not supported and availability is None:
        state = ConnectorConnectionState.UNSUPPORTED

    if parsed.kind == ConnectorStatusQuestionKind.SUPPORT:
        text = format_support_answer(vendor_slug=slug, supported=supported, state=state)
    else:
        text = format_connection_answer(vendor_slug=slug, state=state, supported=supported)

    return ConnectorStatusAnswer(
        text=text,
        kind=parsed.kind,
        vendor_slug=slug,
        state=state,
        source="getConnectorStatus" if not service_error else "unverified",
    )

