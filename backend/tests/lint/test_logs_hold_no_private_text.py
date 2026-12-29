"""What people say, write or search for is not written to the server's logs. Its length may be, or an ID (P27-06).

Reads every logging call in the app and looks at the names of what it writes. It can't see text hidden in an error's own words.
"""
from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
LEVELS = {"debug", "info", "warning", "error", "exception", "critical"}
PRIVATE = {"text", "message", "user_message", "query", "question", "prompt", "transcript", "utterance", "content", "answer", "reply",
           "words", "email", "body", "task_text", "statement", "final_text", "aside_text", "phrase", "q", "raw", "title", "url", "safe_url"}
PRIVATE_ENDINGS = ("_text", "_message", "_query", "_question", "_prompt", "_transcript", "_utterance", "_email", "_reply", "_answer")
NOT_A_PERSONS_WORDS = {("ml/registry.py", "text"),  # what our own file storage answered
                       ("services/grounding_volume_monitor.py", "message"), ("services/runtime_execution_edge_telemetry.py", "message")}  # fixed wording of our own
WRAPPERS = {"str", "repr", "strip", "lower", "replace", "format", "join"}  # The text is still there afterwards.


def names_written(node: ast.AST) -> set[str]:
    if isinstance(node, ast.Name):
        return {node.id}
    if isinstance(node, ast.Attribute):
        return {node.attr}
    if isinstance(node, ast.Subscript):  # A piece of it, or a named field.
        key = node.slice.value if isinstance(node.slice, ast.Constant) else None
        return names_written(node.value) | ({key} if isinstance(key, str) else set())
    if isinstance(node, ast.BoolOp):
        return set().union(*(names_written(v) for v in node.values))
    if isinstance(node, ast.JoinedStr):
        return set().union(set(), *(names_written(v.value) for v in node.values if isinstance(v, ast.FormattedValue)))
    if isinstance(node, ast.Call):
        called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if called == "get" and node.args and isinstance(node.args[0], ast.Constant):
            return {str(node.args[0].value)}
        if called in WRAPPERS:
            inside = [*node.args, *([node.func.value] if isinstance(node.func, ast.Attribute) else [])]
            return set().union(set(), *(names_written(a) for a in inside))
    return set()


def is_private(name: str) -> bool:
    return name in PRIVATE or name.endswith(PRIVATE_ENDINGS)


def private_text_in_logs(source: str) -> list[tuple[int, str]]:
    return [(call.lineno, name) for call in ast.walk(ast.parse(source)) if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
            and call.func.attr in LEVELS and getattr(call.func.value, "id", getattr(call.func.value, "attr", "")) in {"logger", "log", "_logger", "logging"}
            for a in [*call.args, *(k.value for k in call.keywords)] for name in sorted(names_written(a)) if is_private(name)]


def test_the_reader_finds_it():
    found = private_text_in_logs("logger.info('a %r', text[:80])\nlogger.info('a %s', len(text))\nlogger.info(f'a {user.email}')\n"
                                 "logger.info('a %s', row.get('query'))\nlogger.info('a %s', run_id)\nlogger.info('a %s', (query or '')[:9])\n")
    assert found == [(1, "text"), (3, "email"), (4, "query"), (6, "query")]


def test_no_log_line_writes_private_text():
    found = [f"{path.relative_to(APP)}:{line} {name}" for path in sorted(APP.rglob("*.py")) for line, name in private_text_in_logs(path.read_text(encoding="utf-8-sig"))
             if (str(path.relative_to(APP)), name) not in NOT_A_PERSONS_WORDS]
    assert found == []
