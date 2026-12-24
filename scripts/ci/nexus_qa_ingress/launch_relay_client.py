"""Supervised outbound worker. Workflow identity arrives over stdin, not argv."""
import asyncio
from pathlib import Path
import sys
from uuid import UUID

from witness_relay_worker import relay_worker

if __name__ == "__main__":
    try:
        if len(sys.argv) not in (3, 4):
            raise ValueError("unexpected relay arguments")
        asyncio.run(relay_worker(UUID(sys.argv[1]), Path(sys.argv[2]), sys.stdin.read(8193), sys.argv[3] if len(sys.argv) == 4 else None))
    except Exception:
        # No credentials, native evidence or private paths in runner logs.
        sys.exit(1)
