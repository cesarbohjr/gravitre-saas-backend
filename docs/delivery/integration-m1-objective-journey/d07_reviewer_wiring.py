"""D07 wiring check (local disposable stack only): run the pinned M1 journey with the production
goal-recommendation reviewer installed through its real factory.

Not an M1 registered run and not a production reviewer. The journey file is not edited: this wrapper
sets the reviewer's three settings, then installs ``install_goal_recommendation_reviewer`` on the
journey's own FastAPI app as the TestClient is built (the same call ``app.main`` makes at startup),
and records install and review outcomes from the reviewer's own log lines.

The attestor key is a JWT for ``gravitre_model_attestor`` signed with the disposable stack's JWT
secret; nothing here is a real credential. No model provider is configured: on the frozen SLA plan
(one governed write option) the reviewer must decline before any model work, and the journey's
Option A single-write waiver must still hold.

Usage (from the pinned backend directory, same environment as run_case.sh):
    D07_OUT=out.json python d07_reviewer_wiring.py <path to journey_m1b.py>
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import runpy
import sys
import time
from pathlib import Path

import jwt

journey = Path(sys.argv[1]).resolve()
config = json.loads(Path(os.environ["MSP_LOCAL_CONFIG"]).read_text())
now = int(time.time())
attestor_key = jwt.encode({"role": "gravitre_model_attestor", "iss": "supabase", "iat": now, "exp": now + 3600},
                          config["JWT_SECRET"], algorithm="HS256")
os.environ.update({
    "NEXUS_GOAL_REVIEWER_ENABLED": "true",
    "NEXUS_GOAL_REVIEW_POLICY_VERSION": "disposable-d07",
    "NEXUS_ATTESTOR_SUPABASE_KEY": attestor_key,
})

RECORD: dict = {"label": "D07 wiring check; local disposable stack; not a registered run; no production reviewer",
                "installed": None, "install_refusal": None, "reviews": []}


class _Capture(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        if msg.startswith("nexus_goal_reviewer_not_installed"):
            RECORD["install_refusal"] = msg.split("reason=", 1)[-1]
        elif msg.startswith("nexus_goal_review_skipped"):
            parts = dict(p.split("=", 1) for p in msg.split()[1:] if "=" in p)
            RECORD["reviews"].append({"outcome": "skipped", "reason": parts.get("reason"),
                                      "options": parts.get("options")})


_log = logging.getLogger("app.services.nexus_goal_reviewer")
_log.setLevel(logging.INFO)
_log.addHandler(_Capture())

import fastapi.testclient as _tc  # noqa: E402

_orig_init = _tc.TestClient.__init__


def _init(self, app, *a, **k):
    if not getattr(app.state, "_d07_done", False):
        app.state._d07_done = True
        from app.config import get_settings
        from app.services.nexus_goal_reviewer import install_goal_recommendation_reviewer
        get_settings.cache_clear()
        install_goal_recommendation_reviewer(app, get_settings())
        reviewer = app.state.goal_recommendation_reviewer
        RECORD["installed"] = reviewer is not None
        if reviewer is not None:
            async def observed(target, _r=reviewer):
                out = await _r(target)
                if out is not None:
                    RECORD["reviews"].append({"outcome": "attested", "action_key": getattr(target, "action_key", None)})
                return out
            app.state.goal_recommendation_reviewer = observed
        print("D07_INSTALL", json.dumps({"installed": RECORD["installed"], "refusal": RECORD["install_refusal"]}))
    _orig_init(self, app, *a, **k)


_tc.TestClient.__init__ = _init


@atexit.register
def _write() -> None:
    Path(os.environ.get("D07_OUT", "d07-reviewer-wiring.json")).write_text(json.dumps(RECORD, indent=2))
    print("D07_RESULT", json.dumps(RECORD))


sys.path.insert(0, str(journey.parent))
sys.argv = [str(journey)]
runpy.run_path(str(journey), run_name="__main__")
