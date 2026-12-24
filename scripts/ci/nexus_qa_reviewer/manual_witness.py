"""Serve the existing exchange for a separate QA reviewer; never drive it."""
from contextlib import contextmanager
from threading import Thread
from pathlib import Path
import os
import socket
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
    validate_listener(listener)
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


def validate_listener(listener):
    address = listener.getsockname()
    if listener.family == socket.AF_UNIX:
        if not isinstance(address, str) or not address.startswith("/"):
            raise ValueError("filesystem witness socket required")
        path = Path(address)
        parent = path.parent.stat()
        endpoint = path.stat()
        if (path.is_symlink() or path.parent.is_symlink()
                or parent.st_uid != os.geteuid() or endpoint.st_uid != os.geteuid()
                or parent.st_mode & 0o077 or endpoint.st_mode & 0o077):
            raise ValueError("private witness socket required")
    elif listener.family not in {socket.AF_INET, socket.AF_INET6} or address[0] not in (
        "127.0.0.1", "::1"
    ):
        raise ValueError("loopback listener required")


@contextmanager
def serve_private_witness(identity, exchange, directory):
    """Run in the isolated test worker; ingress joins only this Unix socket."""
    directory = Path(directory)
    stat = directory.stat()
    if (not directory.is_absolute() or directory.is_symlink() or not directory.is_dir()
            or stat.st_uid != os.geteuid() or stat.st_mode & 0o077):
        raise ValueError("private witness directory required")
    path = directory / "review.sock"
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        try:
            path.chmod(0o600)
            with serve_manual_witness(identity, exchange, listener):
                yield path
        finally:
            path.unlink(missing_ok=True)
