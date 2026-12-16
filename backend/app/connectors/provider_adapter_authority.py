"""Shared adapter routing rules; do not infer authority from a legacy secret."""
from __future__ import annotations

import re
from typing import Any

from app.core.safe_dict import safe_normalize_stored_dict

MANAGED_AUTH_UNAVAILABLE = "Managed authorization unavailable; reconnect this account"


def is_managed_connector(row: dict[str, Any]) -> bool:
    """A confirmed managed identity owns credential routing, not old native secrets."""
    return safe_normalize_stored_dict(row, key="config").get("auth_provider") == "managed"


def shopify_store_slug(row: dict[str, Any]) -> str:
    """Use the OAuth-bound shop subdomain, retaining legacy shop/domain spellings.

    The value is a DNS label, never a URL or arbitrary host. Both catalog and
    dedicated executors use this same input contract before constructing a URL.
    """
    cfg = safe_normalize_stored_dict(row, key="config")
    value = str(cfg.get("subdomain") or cfg.get("shop") or cfg.get("shop_domain") or "").strip().lower()
    if value.endswith(".myshopify.com"):
        value = value[:-len(".myshopify.com")]
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", value):
        raise ValueError("Reconnect Shopify with a valid store subdomain")
    return value
