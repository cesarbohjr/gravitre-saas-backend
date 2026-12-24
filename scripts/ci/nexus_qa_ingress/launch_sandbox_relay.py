"""Start one credential-free, time-bounded relay in the disposable QA sandbox."""
import argparse
import re
import time
from uuid import UUID

import uvicorn

from witness_relay import Pin, QA_ORIGIN, create_app, relay_origin


def sandbox_app(*, session, origin, repo_id, sha, run, expires, now):
    session = UUID(session)
    if relay_origin(session, origin) == QA_ORIGIN:
        raise ValueError("sandbox mode requires its own session-bound origin")
    if not (re.fullmatch(r"[0-9]{1,20}", repo_id) and re.fullmatch(r"[0-9]{1,20}", run)
            and re.fullmatch(r"[0-9a-f]{40}", sha) and 1 <= expires - now <= 900):
        raise ValueError("invalid scope or expiration")
    return create_app(Pin(session, repo_id, sha, run), window=expires - now)


def main():
    parser = argparse.ArgumentParser()
    for arg in ("session", "origin", "repo-id", "sha", "run"):
        parser.add_argument("--" + arg, required=True)
    parser.add_argument("--expires", type=int, required=True)
    args = vars(parser.parse_args())
    app = sandbox_app(**args, now=int(time.time()))
    uvicorn.run(app, host="0.0.0.0", port=8080, access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
