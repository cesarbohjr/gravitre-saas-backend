"""What a person asked for exactly, in the search box: "a phrase", -without, title:word and source:notion.

Only the search page reads these. In Chat a question is a question: quotes and dashes there are just how people write."""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.connectors.constants import connector_environment_candidates

_ASKED = re.compile(r'(?:(?<!\S)(-)?(?:(title|source):)?|(?<="))(?:"([^"]*)"|(\S+))', re.I)
IDS_AT_ONCE = 100


@dataclass(frozen=True)
class Rule:
    field: str  # text, title or source
    value: str
    wanted: bool = True

    def pattern(self) -> str:
        """The value as whole words, whatever the case or the spacing between them. Understood by PostgreSQL and by Python."""
        words = r"\s+".join(re.escape(word) for word in self.value.split())
        return rf"(^|[^[:alnum:]_]){words}($|[^[:alnum:]_])"

    def fits(self, text: str | None) -> bool:
        """Whether the value is in this text. What it means for the result depends on wanted."""
        return bool(re.search(self.pattern().replace("[^[:alnum:]_]", r"\W"), text or "", re.I))


@dataclass(frozen=True)
class Asked:
    text: str  # What to look for, once the rules are taken out. A phrase stays in it.
    rules: tuple[Rule, ...] = ()

    def of(self, field: str, wanted: bool) -> list[Rule]:
        return [rule for rule in self.rules if rule.field == field and rule.wanted is wanted]

    def allows(self, title: str | None, text: str | None) -> bool:
        """For a record whose whole text is at hand. Its source is checked elsewhere."""
        whole = f"{title or ''}\n{text or ''}"
        return all(rule.fits(title if rule.field == "title" else whole) is rule.wanted for rule in self.rules if rule.field != "source")


def asked_for(query: str) -> Asked:
    words: list[str] = []
    rules: list[Rule] = []
    for without, field, phrase, word in _ASKED.findall(re.sub("[“”„]", '"', query)):
        value = " ".join((phrase or word.strip('"')).split())
        named = field.lower() or "text"
        if not re.search(r"\w", value):
            continue
        if without or field or phrase:
            rules.append(Rule(named, value, not without))
        if not without and named != "source":
            words.append(value)
    return Asked(" ".join(words), tuple(dict.fromkeys(rules)))


def narrowed(builder: Any, asked: Asked, phrase: Rule | None = None) -> Any:
    """A query on rag_chunks that embeds rag_documents!inner, limited to passages with the phrase, in documents with the title."""
    if phrase:
        builder = builder.filter("content", "imatch", phrase.pattern())
    for rule in asked.of("title", True):
        builder = builder.filter("rag_documents.title", "imatch", rule.pattern())
    return builder


def allowed_sources(client: Any, org_id: str, environment_name: str, asked: Asked) -> list[str] | None:
    """The sources asked for, by kind or by name, or None when no source was named."""
    if not any(rule.field == "source" for rule in asked.rules):
        return None
    rows = (client.table("rag_sources").select("id,type,title").eq("org_id", org_id)
            .in_("environment", connector_environment_candidates(environment_name)).is_("deleted_at", "null").execute().data or [])
    wanted, unwanted = asked.of("source", True), asked.of("source", False)

    def is_it(rule: Rule, row: dict[str, Any]) -> bool:
        return str(row.get("type") or "").lower() == rule.value.lower() or rule.fits(row.get("title"))

    # A document has one source, so naming two means either.
    return [str(row["id"]) for row in rows if (not wanted or any(is_it(r, row) for r in wanted)) and not any(is_it(r, row) for r in unwanted)]


def documents_left_out(client: Any, org_id: str, asked: Asked, documents: Iterable[Any]) -> set[str]:
    """Which of these documents say, in any passage or in the title, what was to be left out."""
    ids = sorted({str(document) for document in documents if document})
    out: set[str] = set()
    for start in range(0, len(ids), IDS_AT_ONCE):
        some = ids[start : start + IDS_AT_ONCE]
        for rule in [*asked.of("text", False), *asked.of("title", False)]:
            titled = client.table("rag_documents").select("id").eq("org_id", org_id).in_("id", some).filter("title", "imatch", rule.pattern()).execute()
            out |= {str(row["id"]) for row in titled.data or []}
            if rule.field == "text":
                left = [i for i in some if i not in out]
                # One passage of each is enough, but the answer is a list of passages: read until all of them have been seen.
                while left:
                    rows = (client.table("rag_chunks").select("document_id").eq("org_id", org_id).in_("document_id", left)
                            .filter("content", "imatch", rule.pattern()).limit(1000).execute().data or [])
                    found = {str(row["document_id"]) for row in rows}
                    out |= found
                    left = [i for i in left if i not in found] if len(rows) >= 1000 else []
    return out


def passages_that_fit(client: Any, org_id: str, asked: Asked, rows: list[dict[str, Any]], sources: list[str] | None) -> list[dict[str, Any]]:
    """Of passages found by meaning, those the rules allow. The ones found by words already have been asked for by them.
    With a phrase there is nothing to do here: what has it was found by its words."""
    rows = [row for row in rows if sources is None or str(row.get("source_id")) in sources]
    if rows and asked.of("title", True):
        ids = [str(row.get("id") or row.get("chunk_id")) for row in rows]
        query = client.table("rag_chunks").select("id,rag_documents!inner(title)").eq("org_id", org_id).in_("id", ids[:IDS_AT_ONCE])
        fit = {str(row["id"]) for row in narrowed(query, asked).execute().data or []}
        rows = [row for row in rows if str(row.get("id") or row.get("chunk_id")) in fit]
    return rows


