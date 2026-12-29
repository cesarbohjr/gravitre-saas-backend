"""BE-00: Structured logging with request_id, user_id, org_id."""
import atexit
import copy
import json
import logging
import os
import queue
import sys
from contextvars import ContextVar
from datetime import datetime, timezone
from logging.handlers import QueueHandler, QueueListener
from typing import Any, Callable

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="")
user_id_ctx: ContextVar[str] = ContextVar("user_id", default="")
org_id_ctx: ContextVar[str] = ContextVar("org_id", default="")


class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),  # Of the event, not of its writing.
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }
        extra = getattr(record, "__dict__", {})
        for key in ("request_id", "user_id", "org_id", "event_type"):
            value = extra.get(key)
            if value:
                payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class StructuredLogger(logging.LoggerAdapter):
    def process(self, msg: str, kwargs: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        extra = kwargs.get("extra") or {}
        extra.setdefault("request_id", request_id_ctx.get())
        extra.setdefault("user_id", user_id_ctx.get())
        extra.setdefault("org_id", org_id_ctx.get())
        kwargs["extra"] = extra
        return msg, kwargs


def setup_logging(level: str | None = None) -> None:
    """Configure root logging once at startup."""
    log_level = (level or os.environ.get("LOG_LEVEL") or "INFO").upper()
    use_json = (os.environ.get("LOG_FORMAT") or "").strip().lower() == "json"
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(log_level)
    handler = logging.StreamHandler(sys.stdout)
    if use_json:
        handler.setFormatter(JSONFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s [%(levelname)s] %(name)s request_id=%(request_id)s "
                "user_id=%(user_id)s org_id=%(org_id)s %(message)s",
                defaults={"request_id": "", "user_id": "", "org_id": ""},
            )
        )
    root.addHandler(handler)
    for name in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


class _Handover(QueueHandler):
    """Gives a line to the writing thread, or writes it here when that thread is far behind: never lost, never held in memory without end.

    Python's memory cleanup can log in the middle of any of this, on the same thread. So nothing here takes a lock that
    a second line from the same thread would wait for: a SimpleQueue, and no lock of the handler's own."""

    def __init__(self, waiting: int, write_here: logging.Handler) -> None:
        super().__init__(queue.SimpleQueue())
        self._waiting, self.write_here = waiting, write_here

    def handle(self, record: logging.LogRecord) -> bool:
        kept = self.filter(record)
        if kept:
            self.emit(kept if isinstance(kept, logging.LogRecord) else record)
        return bool(kept)

    def prepare(self, record: logging.LogRecord) -> logging.LogRecord:
        record = copy.copy(record)  # Error reporting reads the original afterwards.
        record.msg, record.args = record.getMessage(), None  # Its values as they are now. The formatter still sees the exception.
        return record

    def enqueue(self, record: logging.LogRecord) -> None:
        if self.queue.qsize() >= self._waiting:
            self.write_here.handle(record)
        else:
            self.queue.put_nowait(record)


def _put_direct_handlers_back() -> None:
    root = logging.getLogger()  # In one step: no line is lost or written twice.
    root.handlers = [h.write_here if isinstance(h, _Handover) else h for h in root.handlers]


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_put_direct_handlers_back)  # A forked child has no writing thread.


def write_logs_from_their_own_thread(waiting: int = 10_000) -> Callable[[], None]:
    """Keep the event loop from waiting for the log's disk or pipe (it held every request for up to 148 ms, 2026-12-29).

    For the API process, once it has started. Returns what writes the rest and puts the direct handlers back."""
    root = logging.getLogger()
    listeners: list[tuple[QueueListener, _Handover]] = []
    for handler in [h for h in root.handlers if type(h) is logging.StreamHandler]:
        handover = _Handover(waiting, handler)
        listener = QueueListener(handover.queue, handler)
        listener.start()
        root.handlers = [handover if h is handler else h for h in root.handlers]
        listeners.append((listener, handover))

    def stop() -> None:
        atexit.unregister(stop)
        _put_direct_handlers_back()
        while listeners:
            listener, handover = listeners.pop()
            listener.stop()
            while not handover.queue.empty():  # From a thread that took the old handler just before.
                handover.write_here.handle(handover.queue.get_nowait())
    atexit.register(stop)  # An exit that skips the shutdown still writes them.
    return stop


def get_logger(name: str) -> StructuredLogger:
    base = logging.getLogger(name)
    if not base.handlers and not logging.getLogger().handlers:
        setup_logging()
    return StructuredLogger(base, {})
