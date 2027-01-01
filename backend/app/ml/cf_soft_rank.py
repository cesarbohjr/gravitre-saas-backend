"""CF v1 soft-rank — reorder heuristic cards by item affinity; never drop cards."""
from __future__ import annotations

from typing import Any

import numpy as np

from app.ml.cf_interaction_ingest import (
    item_key_card,
    item_key_connector,
    item_key_pack,
)


LIKED_BY_PEOPLE_LIKE_THEM = 0.7  # The rest is how much the workspace uses it.


def one_order(factors: np.ndarray, popular: np.ndarray) -> np.ndarray:
    """What people like them chose and what is popular, each from 0 to 1 over the items compared (the last axis), then added.

    Popularity is a sum over everybody. Added as it is, it grows with the workspace until it decides the order alone.
    An item the factors don't know (NaN) is neither liked nor disliked.
    """
    def scaled(values: np.ndarray) -> np.ndarray:
        known = ~np.isnan(values)
        low = np.min(values, axis=-1, keepdims=True, where=known, initial=np.inf)
        span = np.max(values, axis=-1, keepdims=True, where=known, initial=-np.inf) - low
        return np.where(known & (span > 1e-12), (values - low) / np.where(span > 1e-12, span, 1.0), 0.5)

    return LIKED_BY_PEOPLE_LIKE_THEM * scaled(factors) + (1.0 - LIKED_BY_PEOPLE_LIKE_THEM) * scaled(popular)


def card_item_keys(card: dict[str, Any]) -> list[str]:
    """Map a heuristic card to CF item keys (card + connector/pack evidence)."""
    keys: list[str] = []
    card_id = str(card.get("id") or "").strip()
    if card_id:
        keys.append(item_key_card(card_id))
    evidence = card.get("evidence") if isinstance(card.get("evidence"), dict) else {}
    vendor = str(evidence.get("vendor") or "").strip().lower()
    if vendor:
        keys.append(item_key_connector(vendor))
    pack_id = str(
        evidence.get("suggestedPackId")
        or evidence.get("packId")
        or evidence.get("pack_id")
        or evidence.get("suggestedPack")
        or ""
    ).strip().lower()
    if pack_id:
        keys.append(item_key_pack(pack_id))
    # pack-{vendor}-{pack_id} card ids
    if card_id.startswith("pack-"):
        parts = card_id.split("-", 2)
        if len(parts) >= 3:
            keys.append(item_key_connector(parts[1]))
            keys.append(item_key_pack(parts[2]))
    elif card_id.startswith("unused-") or card_id.startswith("nonexec-"):
        vendor_from_id = card_id.split("-", 1)[-1].strip().lower()
        if vendor_from_id:
            keys.append(item_key_connector(vendor_from_id))
    # de-dupe preserving order
    seen: set[str] = set()
    out: list[str] = []
    for key in keys:
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _best(card: dict[str, Any], scores: dict[str, float], missing: float) -> float:
    return max((float(scores[key]) for key in card_item_keys(card) if key in scores), default=missing)


def soft_rank_cards(
    cards: list[dict[str, Any]],
    affinity: dict[str, float],
    *,
    mf_scores: dict[str, float] | None = None,
    method: str = "item_affinity",
) -> list[dict[str, Any]]:
    """Stable soft-rank by CF affinity / MF. Never drops cards. Advisory annotations only."""
    scores = np.array([_best(card, affinity, 0.0) for card in cards])
    if mf_scores and cards:
        scores = one_order(np.array([_best(card, mf_scores, np.nan) for card in cards]), scores)
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for idx, card in enumerate(cards):
        cf_score = float(scores[idx])
        enriched = dict(card)
        enriched["cf_score"] = round(cf_score, 4)
        enriched["cf_ranked"] = True
        enriched["cf_method"] = method
        scored.append((cf_score, idx, enriched))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [row for _, _, row in scored]
