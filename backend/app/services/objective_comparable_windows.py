"""A bounded, provider-neutral comparison for complete, sealed source reads."""
from __future__ import annotations
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import NamedTuple


class Slice(NamedTuple):
    source: str
    scope: str
    metric: str
    method: str
    unit: str
    start: date
    end_exclusive: date
    complete: bool
    numerator: Decimal
    denominator: Decimal
    receipt_ids: tuple[str, ...]


def compare_windows(earlier: Slice, later: Slice) -> dict[str, str]:
    """Only matched windows with observed census read receipts can support a trend."""
    def no(reason):
        return {"status": "unknown", "reason": reason}
    if earlier[:5] != later[:5] or not all(earlier[:5]):
        return no("source_scope_or_measurement_mismatch")
    if earlier.complete is not True or later.complete is not True:
        return no("partial_coverage")
    if earlier.end_exclusive != later.start or not (
        earlier.start < earlier.end_exclusive and later.start < later.end_exclusive
        and (earlier.end_exclusive - earlier.start) == (later.end_exclusive - later.start)
    ):
        return no("noncomparable_windows")
    ea, la = earlier.receipt_ids, later.receipt_ids
    if (not ea or not la or not all(ea + la) or len(set(ea + la)) != len(ea) + len(la)):
        return no("read_proof_missing_or_reused")
    for packet in (earlier, later):
        if (not isinstance(packet.numerator, Decimal) or not packet.numerator.is_finite()
                or not isinstance(packet.denominator, Decimal) or not packet.denominator.is_finite()
                or packet.denominator <= 0):
            return no("measurement_not_computable")
    # Use cross multiplication for direction instead of rounded rates.
    left = Fraction(earlier.numerator) * Fraction(later.denominator)
    right = Fraction(later.numerator) * Fraction(earlier.denominator)
    return {"status":"observed", "direction":"up" if right > left else ("down" if right < left else "flat"),
            "earlier": str(earlier.numerator / earlier.denominator),
            "later": str(later.numerator / later.denominator)}
