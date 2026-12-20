"""Test-only guard: while a Gate 4 deadline observer call runs, it may only read.

The observer abstains by swallowing exceptions, so a write or a new client opened inside it
would not fail the behavioural tests. This guard records, to a JSON-lines file, every SQL
statement executed and every client factory or new connection opened while an observer
function is on the stack. It records instead of raising, so the observer's own exception
handling can't hide a violation. It is installed in the test process and, through
``child_prelude``, in each restart subprocess.
"""
from __future__ import annotations

import functools
import json
import os
import re
import sys
import threading

OBSERVER_FUNCTIONS = ("capture", "evaluate", "reopen", "recovered_timing", "_lineage", "_restore")
FACTORIES = (
    ("supabase", "create_client"),
    ("app.core.db", "get_supabase_client"),
    ("app.core.db", "shared_service_client"),
    ("app.workflows.repository", "get_supabase_client"),
    ("app.billing.service", "get_supabase_client"),
)
ENV = "GRAVITRE_DEADLINE_OBSERVER_GUARD_LOG"
# A SELECT can still write: the SQL adapter sends client.rpc() as
# "SELECT ... FROM public.<fn>(...)" or "SELECT public.<fn>(...)". Any call to a public
# function, set_config, a sequence or a row lock counts as a write. No observer read
# needs one today; add a reviewed read-only function here if that changes.
READ_ONLY_FUNCTIONS: frozenset[str] = frozenset()
_FUNCTION_CALL = re.compile(r'\bpublic\s*\.\s*"?(\w+)"?\s*\(', re.IGNORECASE)
_SIDE_EFFECT = re.compile(r"\b(set_config|nextval|setval|pg_advisory\w*)\s*\(|\bFOR\s+(UPDATE|NO\s+KEY\s+UPDATE|SHARE|KEY\s+SHARE)\b",
                          re.IGNORECASE)

_state = threading.local()


def _depth() -> int:
    return getattr(_state, "depth", 0)


def _emit(log: str, kind: str, detail: str) -> None:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"pid": os.getpid(), "kind": kind, "detail": detail}) + "\n")


def _replace_everywhere(setattr_, original, replacement) -> None:
    """Rebind every module-level reference to ``original`` (covers ``from x import f``)."""
    for module in list(sys.modules.values()):
        namespace = getattr(module, "__dict__", None)
        if not isinstance(namespace, dict):
            continue
        for name, value in list(namespace.items()):
            if value is original:
                setattr_(module, name, replacement)


def install(log: str, setattr_=setattr) -> None:
    """Install the guard. ``setattr_`` may be ``monkeypatch.setattr`` so it is undone."""
    import importlib

    import psycopg

    from app.ml import workflow_deadline

    for name in OBSERVER_FUNCTIONS:
        original = getattr(workflow_deadline, name)

        def make(fn, label):
            @functools.wraps(fn)
            def observed(*args, **kwargs):
                _state.depth = _depth() + 1
                _emit(log, "enter", label)
                try:
                    return fn(*args, **kwargs)
                finally:
                    _state.depth -= 1
            return observed

        _replace_everywhere(setattr_, original, make(original, name))

    def sql_text(cursor, query) -> str:
        try:
            text = query if isinstance(query, str) else query.as_string(cursor)
        except Exception:  # noqa: BLE001 - record what we can
            text = repr(query)
        return " ".join(str(text).split())

    original_execute = psycopg.Cursor.execute

    @functools.wraps(original_execute)
    def execute(self, query, *args, **kwargs):
        if _depth():
            text = sql_text(self, query)
            read = is_read(text)
            _emit(log, "select" if read else "write", text[:300])
        return original_execute(self, query, *args, **kwargs)

    setattr_(psycopg.Cursor, "execute", execute)

    original_connect = psycopg.Connection.connect

    def connect(cls, *args, **kwargs):
        if _depth():
            _emit(log, "connection", "psycopg.Connection.connect")
        return original_connect.__func__(cls, *args, **kwargs)

    setattr_(psycopg.Connection, "connect", classmethod(connect))

    for module_name, attr in FACTORIES:
        module = importlib.import_module(module_name)
        original = getattr(module, attr)

        def make_factory(fn, label):
            @functools.wraps(fn)
            def factory(*args, **kwargs):
                if _depth():
                    _emit(log, "factory", label)
                return fn(*args, **kwargs)
            return factory

        _replace_everywhere(setattr_, original, make_factory(original, f"{module_name}.{attr}"))


def is_read(text: str) -> bool:
    """A plain SELECT that calls no public function and has no side-effecting call or lock."""
    if not text.upper().startswith("SELECT "):
        return False
    if any(name not in READ_ONLY_FUNCTIONS for name in _FUNCTION_CALL.findall(text)):
        return False
    return _SIDE_EFFECT.search(text) is None


def child_prelude(log: str) -> str:
    """Python source to run first in a restart subprocess."""
    return f"from tests.db.deadline_observer_guard import install; install({log!r}); "


def read(log: str) -> list[dict[str, str]]:
    if not os.path.exists(log):
        return []
    with open(log, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]
