"""Shared monetary evidence rules. No implied currency or exchange rate."""
from __future__ import annotations

import re
from math import isfinite
from typing import Any


def currency_code(value: Any) -> str | None:
    """Normalize a source-provided three-letter currency code, never guess it."""
    if not isinstance(value, str) or re.fullmatch(r"[A-Za-z]{3}", value.strip()) is None:
        return None
    return value.strip().upper()


def finite_number(value: Any) -> bool:
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False
