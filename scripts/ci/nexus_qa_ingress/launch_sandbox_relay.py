"""Start one credential-free, time-bounded relay in the disposable QA sandbox."""
import argparse
from pathlib import Path
import tempfile
import re
import time
from uuid import UUID

import uvicorn

from witness_relay import Pin, QA_ORIGIN, create_app, relay_origin


def sandbox_app(*, session, origin, repo_id, sha, run, expires, now, worker_join=None):
    session = UUID(session)
    if relay_origin(session, origin) == QA_ORIGIN:
        raise ValueError("sandbox mode requires its own session-bound origin")
    if not (re.fullmatch(r"[0-9]{1,20}", repo_id) and re.fullmatch(r"[0-9]{1,20}", run)
            and re.fullmatch(r"[0-9a-f]{40}", sha) and 1 <= expires - now <= 900):
        raise ValueError("invalid scope or expiration")
    return create_app(Pin(session, repo_id, sha, run), window=expires - now, worker_join=worker_join)


def join_marker(marker, value):
    """Sandbox-private positive handshake observation, not a liveness check."""
    def worker_join(accepted):
        if not accepted:
            marker.unlink(missing_ok=True)
            return
        pending = marker.with_suffix(".pending")
        with pending.open("x") as handle:
            handle.write(value + "\n")
        pending.replace(marker)

    return worker_join


def main():
    parser = argparse.ArgumentParser()
    for arg in ("session", "origin", "repo-id", "sha", "run"):
        parser.add_argument("--" + arg, required=True)
    parser.add_argument("--expires", type=int, required=True)
    args = vars(parser.parse_args())
    with tempfile.TemporaryDirectory(prefix="nexus-join-", dir="/tmp") as directory:
        marker = Path(directory) / "authenticated-worker-accepted"
        value = f"{args['run']}:{args['sha']}"
        print(f"Sandbox-local join marker: {marker}", flush=True)

        worker_join = join_marker(marker, value)
        app = sandbox_app(**args, now=int(time.time()), worker_join=worker_join)
        uvicorn.run(app, host="0.0.0.0", port=8080, access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
