"""Routing view of a request. Constraints remain in the original tool prompt.

Negative clauses and requests for trace/approval presentation are not executable
steps. This helper selects candidates only; it never authorizes an action.
"""
from __future__ import annotations

import re

_CLAUSE = re.compile(r"(?<=[.!?;])\s+|\s+(?:but|however)\s+", re.I)
_NEGATIVE = re.compile(r"\b(?:do\s+not|don['’]?t|never|must\s+not|without)\s+|(?:^|,\s*)no\s+(?!later\b|more\s+than\b|less\s+than\b)", re.I)
_QUOTED = re.compile(r'"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’|`[^`\n]*`|(?<!\w)\x27[^\x27\n]*\x27(?!\w)')
_META = re.compile(
    r"^(?:first\s+)?(?:show|report|preserve|include|return|provide|list)\b"
    r".*\b(?:approval|trace\s+marker|(?:recommendation|approval|workflow\s+run)\s+ids?)\b",
    re.I,
)


def actionable_clauses(message: str) -> list[str]:
    quoted: list[str] = []

    def protect(match: re.Match[str]) -> str:
        quoted.append(match.group())
        return f"\x00quoted{len(quoted) - 1}\x00"

    protected = _QUOTED.sub(protect, message or "")
    clauses: list[str] = []
    for clause in _CLAUSE.split(protected):
        # A trailing constraint can share a sentence with the positive request.
        # Keep only its positive prefix for routing, never the prohibited verb.
        clause = _NEGATIVE.split(clause, maxsplit=1)[0].strip(" ,.;")
        if clause and not _META.search(clause):
            for index, literal in enumerate(quoted):
                clause = clause.replace(f"\x00quoted{index}\x00", literal)
            clauses.append(clause)
    return clauses


def action_intent_text(message: str) -> str:
    # Literal message bodies and names are parameters, not connector requests.
    return _QUOTED.sub(" ", ". ".join(actionable_clauses(message)))


_PAST = (r"(?:did(?:n['’]?t)?|(?:was|were)(?:n['’]?t)?(?!\s+(?:just\s+)?(?:wondering|hoping|thinking))"
         r"|(?:have|has|had)(?:n['’]?t)?\s+(?:you|we|i|they|he|she|it|this|that|anyone|someone|the\s+\w+\s+been))\b")
# "How long ago did you make it?" has words before the verb. Before "was" they start a condition: "When a deal was won, create ..."
_ASKS_ABOUT_PAST = re.compile(
    r"^\W*(?:(?:and|so|but|ok(?:ay)?|wait|hey|hi|oh|um|also)\b\W*)*"
    rf"(?:(?:how|why|when|where)(?:\s+exactly)?\s+|(?:how|why|when|where)\b[^.!?,]*?\b(?=did)|(?:what|who|which)\b[^.!?,]*?\b)?{_PAST}|^\W*who\s+(?:created|built|made|set\s+up)\b", re.I)
_THEN_ASKS = re.compile(
    r"(?:[,:–—]|\s-\s|\bif\s+not\b)\s*(?:(?:and|so|then|please|now|just|also|if\s+not|can\s+you|could\s+you)\b[,\s]*)*"
    r"((?:create|build|make|set\s+up|stage|propose)\b.*)", re.I | re.S)
_REALLY_ASKS = re.compile(r"\b(?:if\s+not|please|can\s+you|could\s+you)\b", re.I)


def without_questions_about_past(message: str) -> str:
    """"Did you create the assignment?" asks what happened. Only what is said besides it can ask for new work."""
    kept = []
    for part in _CLAUSE.split(message or ""):
        if _ASKS_ABOUT_PAST.search(part):
            then = _THEN_ASKS.search(part)  # "How did it go - create an assignment to ask Bob"
            # "Did you create the assignment, and create the workflow?" is one question about both.
            part = then.group(1) if then and (not part.rstrip().endswith("?") or _REALLY_ASKS.search(part)) else ""
        kept.append(part)
    return " ".join(filter(None, kept))


def is_native_work_request(message: str) -> bool:
    """Explicit Gravitre work must never be fulfilled with a connected app fallback."""
    text = action_intent_text(message)
    return bool(re.search(
        r"\b(?:internal\s+gravitre|gravitre(?:['’]s)?\s+(?:assignment|workflow|play|agent)|"
        r"(?:assignment|workflow|play|agent)\b[^.!?;]{0,80}\b(?:in|within)\s+gravitre)\b",
        text, re.I,
    ))
