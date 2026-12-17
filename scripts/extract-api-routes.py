"""Extract FastAPI route inventory for entitlement audit."""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))

from app.main import app  # noqa: E402
from app.billing.route_entitlement_registry import inventory_runtime_routes  # noqa: E402


def main() -> None:
    rows = inventory_runtime_routes(app.routes)
    out = REPO / "docs" / "delivery" / "route-inventory.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"Wrote {len(rows)} routes to {out}")

if __name__ == "__main__":
    main()
