# DIAGNOSTIC helper (disposable database only); see README "DIAGNOSTIC at Core 749ff71d3".
"""DIAGNOSTIC, disposable DB only. The unmodified seed stops at the first uncertified outcome_pack
(index 143), before the Play listings. This publishes only catalog assets of type 'play' whose slug
starts with growth-pipeline-play- or sales-pipeline-play-, through the same upsert_catalog_asset."""
import json
import os

from app.marketplace.seed_service import fetch_publisher_id, list_catalog_assets, upsert_catalog_asset

from supabase import create_client

c = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])
pub = fetch_publisher_id(c, slug="gravitre")
done = []
for a in list_catalog_assets():
    if a.asset_type == "play" and a.slug.startswith(("growth-pipeline-play-", "sales-pipeline-play-")):
        done.append(upsert_catalog_asset(c, pub, a)["slug"])
print(json.dumps({"published": done, "count": len(done)}))
