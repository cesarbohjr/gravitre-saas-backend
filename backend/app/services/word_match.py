"""Whether a text mentions a keyword, as a word rather than as part of another."""
from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache


# Abbreviations take only a plural: "pos" isn't in "posed", nor "soc" in "soccer".
_ABBREVIATIONS = frozenset({"api", "arr", "crm", "mrr", "pos", "seo", "sla", "soc", "sow"})


@lru_cache(maxsize=4096)
def _pattern(keyword: str) -> re.Pattern[str]:
    # A longer keyword finds what it begins ("forecasting") and its "re" form ("redeploy"). A short one only takes a word
    # ending: "arr" isn't in "arrange" and "ads" isn't in "reads", but "run" is in "running" and "code" in "coders".
    if len(keyword) > 4:
        return re.compile(rf"(?<!\w)(?:re)?{re.escape(keyword)}")
    if keyword in _ABBREVIATIONS:
        return re.compile(rf"(?<!\w){keyword}s?(?!\w)")
    last = re.escape(keyword[-1])
    endings = rf"e?s|{last}?(?:ing|ed|ers?)" + ("|d|rs?" if keyword.endswith("e") else "")
    stem = rf"|{re.escape(keyword[:-1])}ing" if keyword.endswith("e") else ""
    return re.compile(rf"(?<!\w)(?:{re.escape(keyword)}(?:{endings})?{stem})(?!\w)")


def mentions(text: str, keyword: str) -> bool:
    keyword = keyword.strip().lower()
    return bool(keyword) and bool(_pattern(keyword).search(text.lower()))


def mentions_any(text: str, keywords: Iterable[str]) -> bool:
    return any(mentions(text, keyword) for keyword in keywords)
