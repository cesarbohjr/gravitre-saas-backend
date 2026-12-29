"""One set of trusted certificates for the whole process.

Without it every new ``httpx`` client reads and parses the certificate file again: about 10 ms of processor time that the
other requests of this process wait for.
"""
from __future__ import annotations

import ssl
from functools import lru_cache

import httpx


@lru_cache(maxsize=1)
def trusted() -> ssl.SSLContext:
    """For ``httpx.Client(verify=trusted())``. Certificates and names are checked as without it."""
    return httpx.create_ssl_context()
