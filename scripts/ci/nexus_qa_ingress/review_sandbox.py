"""Interactive reviewer client for synthetic Nexus checkpoints; never auto-acknowledges."""
import argparse
import getpass
from hashlib import sha256
import json
import sys
import warnings
from time import monotonic, sleep
from uuid import UUID

import httpx

from witness_relay import DIGEST, MAX_ORIGINAL, QA_ORIGIN, TOKEN, relay_origin


def review(client, session, origin, token, *, confirm, show):
    origin = relay_origin(session, origin)
    if origin == QA_ORIGIN or not TOKEN.fullmatch(token) or len(token) > 8192:
        raise ValueError("require the session-bound sandbox and a reviewer bearer")
    base = f"{origin}/rehearsal/{session}"
    headers = {"Authorization": "Bearer " + token}

    def send(method, path, expected, **kwargs):
        stop = monotonic() + 25
        while True:
            with client.stream(method, base + path, headers={**headers, **({"Content-Type":"application/json"} if method == "POST" else {})}, follow_redirects=False,
                               **kwargs) as response:
                if response.status_code == 425 and method == "GET" and monotonic() < stop:
                    pass
                elif response.status_code != expected:
                    raise RuntimeError(f"Reviewer action refused: {method} {path} (HTTP {response.status_code})")
                elif method != "GET":
                    return None
                else:
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        if len(raw) + len(chunk) > MAX_ORIGINAL:
                            raise ValueError("review material exceeds size limit")
                        raw.extend(chunk)
                    digest = response.headers.get("X-Rehearsal-Original", "")
                    bundle = response.headers.get("X-Rehearsal-Bundle", "")
                    if not DIGEST.fullmatch(digest) or bundle != sha256(raw).hexdigest():
                        raise ValueError("review bundle does not match its digest")
                    parsed = json.loads(raw)
                    if not isinstance(parsed, dict):
                        raise ValueError("review bundle is not an object")
                    return parsed, digest, bundle
            sleep(.15)

    for phase in ("pre", "post"):
        digests = []
        for slot, label in (("off", "app"), ("on", "SQL")):
            data, digest, bundle = send("GET", f"/{phase}/{slot}/originals", 200)
            show(f"{phase.upper()} · {label} original · {digest}")
            show(json.dumps(data, indent=2, ensure_ascii=True))
            if confirm(f"Type INSPECTED after reading {phase} {label}, or REFUSE: ") != "INSPECTED":
                send("POST", f"/{phase}/refuse", 204, content=b"null")
                return False
            send("POST", f"/{phase}/{slot}/inspect", 204, json=bundle)
            digests.append(digest)
        phrase = f"ACK {phase.upper()}"
        if confirm(f"Type {phrase} to acknowledge both {phase} originals, or REFUSE: ") != phrase:
            send("POST", f"/{phase}/refuse", 204, content=b"null")
            return False
        send("POST", f"/{phase}/acknowledge", 204, json=digests)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=UUID, required=True)
    parser.add_argument("--origin", required=True)
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.error("interactive terminal required")
    try:
        if relay_origin(args.session, args.origin) == QA_ORIGIN:
            raise ValueError("require the rehearsal sandbox")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = getpass.getpass("Acceptance Viewer access token (hidden): ")
        with httpx.Client(timeout=6, trust_env=False, follow_redirects=False) as client:
            passed = review(client, args.session, args.origin, token, confirm=input, show=print)
    except (ValueError, RuntimeError, httpx.HTTPError, getpass.GetPassWarning, EOFError, KeyboardInterrupt) as error:
        # Never dump HTTP exceptions, request headers or exception payloads.
        message = str(error) if type(error) is RuntimeError else "Reviewer stopped; no further checkpoints sent."
        print(message, file=sys.stderr)
        return 1
    print("Both checkpoints acknowledged." if passed else "Reviewer refused; stopped.")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
