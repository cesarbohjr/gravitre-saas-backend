"""Serve the existing exchange for a separate QA reviewer; never drive it."""
from contextlib import contextmanager
from threading import Thread
from time import monotonic, sleep

import uvicorn

from connected_view import create_connected_view


@contextmanager
def serve_manual_witness(identity, exchange, listener):
    """Attach only to a pre-bound loopback socket behind a controlled QA ingress.

    The caller owns database and evidence generation. This adapter deliberately
    accepts no reviewer credentials, and never approves or retries a checkpoint.
    Closing the ingress cancels any blocked producer or checkpoint wait.
    """
    if listener.getsockname()[0] not in ("127.0.0.1", "::1"):
        raise ValueError("loopback listener required")
    server = uvicorn.Server(uvicorn.Config(
        create_connected_view(identity, exchange), access_log=False,
        proxy_headers=False, lifespan="off", timeout_keep_alive=3,
        timeout_graceful_shutdown=3, log_level="warning",
    ))
    thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    try:
        thread.start()
        deadline = monotonic() + 3.0
        while not server.started and thread.is_alive() and monotonic() < deadline:
            sleep(.01)
        if not server.started:
            raise RuntimeError("witness listener did not start")
        yield
    finally:
        exchange.close()
        server.should_exit = True
        if thread.ident is not None:
            thread.join(5)
            if thread.is_alive():
                raise RuntimeError("witness listener did not stop")
