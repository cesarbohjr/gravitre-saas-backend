"""HARNESS ONLY: activates the S2 HubSpot redirect in any Python process started with this folder on
PYTHONPATH and S2_HUBSPOT_FIXTURE set (e.g. the worker the restart case kills and restarts)."""
import os

if os.environ.get("S2_HUBSPOT_FIXTURE"):
    import s2_hubspot_redirect

    s2_hubspot_redirect.install()
