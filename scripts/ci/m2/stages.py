"""Where a page read spends its time. For trials only: it isn't on in a scored run, and nothing in the product knows of it.

In the API (install): each GET is split into the parts below. Its wait for the interpreter can't be read directly, so a thread
in the API also asks for 5 ms of sleep over and over and notes how late it wakes.
Beside the API (python stages.py probe ...): a process of its own that sleeps the same way and asks the database's REST server
for one row, so a slower machine or a slower database shows there without the API's Python in between.
"""
from __future__ import annotations

import contextvars
import json
import os
import sys
import threading
import time
from collections import Counter
from pathlib import Path

READ = contextvars.ContextVar("m2_read", default=None)
ASKED = contextvars.ContextVar("m2_asked", default=None)  # The database calls of the chat this code works for.
BEGIN = contextvars.ContextVar("m2_begin", default=None)  # When that chat began, and its calls of the first second.
NAP, EVERY = 0.005, 0.1
now = time.perf_counter


def add(name: str, seconds: float) -> None:
    rec = READ.get()
    if rec is not None:
        rec[name] = rec.get(name, 0.0) + seconds


def caller() -> str:
    """The two nearest functions of the app that asked for this, leaving out the parts every call goes through."""
    frame, names = sys._getframe(2), []
    while frame is not None and len(names) < 2:
        name = frame.f_code.co_filename
        if "/backend/app/" in name and "/app/core/" not in name:
            names.append(f"{name.split('/backend/app/')[1]}:{frame.f_code.co_name}")
        frame = frame.f_back
    return " < ".join(names)


def naps(write, who: str) -> None:
    while True:
        time.sleep(EVERY)
        began = now()
        time.sleep(NAP)
        write({"at": time.time(), "nap": who, "late_s": round(now() - began - NAP, 5)})


def install(path: str):
    """Before the app is imported. Returns what to wrap the app in."""
    import anyio.to_thread

    out, lock = open(path, "a", buffering=1), threading.Lock()  # noqa: SIM115

    def write(row: dict) -> None:
        with lock:
            out.write(json.dumps(row) + "\n")

    run_sync = anyio.to_thread.run_sync

    async def timed_run_sync(func, *args, **kwargs):
        if READ.get() is None:
            return await run_sync(func, *args, **kwargs)
        asked, ended = now(), [0.0]

        def inside(*a):
            add("thread_wait_s", now() - asked)
            began, cpu = now(), time.thread_time()
            try:
                return func(*a)
            finally:
                add("thread_cpu_s", time.thread_time() - cpu)
                add("in_thread_s", now() - began)
                ended[0] = now()
        try:
            return await run_sync(inside, *args, **kwargs)
        finally:
            if ended[0]:
                add("back_on_loop_s", now() - ended[0])
            add("off_loop_s", now() - asked)
    anyio.to_thread.run_sync = timed_run_sync

    from app.core import db_transport

    class Room:
        def __init__(self, room) -> None:
            self.room, self.release = room, room.release

        def acquire(self, *args, **kwargs):
            began = now()
            try:
                return self.room.acquire(*args, **kwargs)
            finally:
                add("connection_wait_s", now() - began)

    made, ask = db_transport.LeanTransport.__init__, db_transport.LeanTransport._ask

    def timed_init(self, *args, **kwargs) -> None:
        made(self, *args, **kwargs)
        self._room = Room(self._room)

    def timed_ask(self, *args, **kwargs):
        request, calls = args[2], ASKED.get()
        what = (request.method, request.url.raw_path.decode(), caller())
        with lock:
            (others if calls is None else calls).append(what if calls is not None else (what[0], what[1].split("?")[0], what[2]))
        began, cpu = now(), time.thread_time()
        try:
            return ask(self, *args, **kwargs)
        finally:
            spent = time.thread_time() - cpu
            if threading.current_thread() is threading.main_thread():  # The event loop's: every other request waited for this answer.
                write({"at": time.time(), "asked_on_the_loop": what[1].split("?")[0], "by": what[2], "ms": round(1e3 * (now() - began), 1)})
            if (chat := BEGIN.get()) and began - chat[0] < 1:
                chat[1].append([round(1e3 * (began - chat[0]), 1), round(1e3 * (now() - began), 1), threading.current_thread().name, *what[1:]])
            add("database_calls", 1)
            add("database_cpu_s", spent)
            add("database_wait_s", now() - began - spent)  # Its answer, and the interpreter again once it came.
    db_transport.LeanTransport.__init__, db_transport.LeanTransport._ask = timed_init, timed_ask

    open_now, others = {"chat": 0, "other": 0}, []

    def note_others() -> None:
        """Calls made for something else than a chat: other pages, schedulers, and work a chat left to other threads."""
        while True:
            time.sleep(20)
            with lock:
                taken = Counter(others)
                others.clear()
            write({"at": time.time(), "not_for_a_chat": [[n, *what] for what, n in taken.most_common(60)]})
    threading.Thread(target=note_others, daemon=True).start()

    def wrap(app):
        async def timed(scope, receive, send):
            if scope["type"] != "http":
                return await app(scope, receive, send)
            began, kind = now(), "chat" if scope["path"].endswith("/assistant/chat") else "other"
            head = dict(scope["headers"])
            rec = None
            if scope["method"] == "GET" and scope["path"].startswith("/api/"):
                rec = {"at": time.time(), "path": scope["path"], "lane": head.get(b"x-m2-lane", b"").decode(), "beside": dict(open_now)}
            mine, calls = READ.set(rec), [] if kind == "chat" else None
            asked = ASKED.set(calls)
            began_at = (began, []) if kind == "chat" else None
            opened = BEGIN.set(began_at)
            open_now[kind] += 1
            try:
                await app(scope, receive, send)
            finally:
                open_now[kind] -= 1
                READ.reset(mine)
                ASKED.reset(asked)
                BEGIN.reset(opened)
                if calls is not None:
                    with lock:
                        done = list(calls)
                    same = Counter((m, path) for m, path, _ in done)
                    write({"at": time.time(), "chat_calls": len(done), "chat_s": round(now() - began, 3),
                           "exact_repeats": sum(n - 1 for (m, _), n in same.items() if m == "GET" and n > 1),
                           "first_second": [[at, ms, thread, path.split("?")[0], who] for at, ms, thread, path, who in list(began_at[1])],
                           "calls": [[n, m, path[:300], who] for (m, path, who), n in Counter(done).most_common()]})
                if rec is not None:
                    rec["total_s"] = now() - began
                    write({k: round(v, 5) if isinstance(v, float) else v for k, v in rec.items()})
        return timed

    threading.Thread(target=naps, args=(write, "api"), daemon=True).start()
    return wrap


class Statements:
    """How long each kind of statement took inside the database in a phase, waiting for locks and disk included, planning not.

    It covers everything asked in the phase, not only the quiet lane. Statements inside a function are counted in its call.
    """

    def __init__(self, dsn: str) -> None:
        self.dsn, self.taken, self.dropped, self.broke = dsn, {}, {}, None

    def take(self, name: str) -> None:
        import psycopg

        try:
            with psycopg.connect(self.dsn, connect_timeout=5, options="-c default_transaction_read_only=on -c statement_timeout=5000") as db:
                where = db.execute("""SELECT quote_ident(n.nspname) FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
                                      WHERE e.extname = 'pg_stat_statements'""").fetchone()
                self.taken[name] = {row[0]: row[1:] for row in db.execute(
                    f"""SELECT queryid, sum(calls)::float, sum(total_exec_time)::float, left(min(query), 220)
                        FROM {where[0]}.pg_stat_statements WHERE toplevel GROUP BY 1""").fetchall()}
                self.dropped[name] = db.execute(f"SELECT dealloc FROM {where[0]}.pg_stat_statements_info").fetchone()[0]
        except Exception as exc:  # noqa: BLE001 - a trial without this is still judged
            self.broke = f"{type(exc).__name__}: {exc}"[:200]

    def told(self, phases: dict[str, tuple[str, str]]) -> dict:
        out = {"broke": self.broke, "dropped_from_the_statistics": self.dropped}
        for name, (first, last) in phases.items():
            if first not in self.taken or last not in self.taken:
                continue
            before = self.taken[first]
            made = [(n - before.get(q, (0, 0))[0], ms - before.get(q, (0, 0))[1], text) for q, (n, ms, text) in self.taken[last].items()]
            made = sorted((m for m in made if m[0] > 0), key=lambda m: -m[1])
            calls, ms = sum(m[0] for m in made), sum(m[1] for m in made)
            out[name] = {"statements": round(calls), "in_database_ms": round(ms, 1), "mean_ms": round(ms / calls, 3) if calls else None,
                         "most_time": [{"n": round(n), "in_database_ms": round(t, 1), "mean_ms": round(t / n, 3), "sql": text} for n, t, text in made[:15]]}
        return out


def why_frozen(asked: dict, write, what_for: str = "read") -> None:
    """Only while the probe has waited over half a second: what the database's sessions wait for, and the machine's disk and CPU pressure.

    It has its own connection, opened before anything is slow, so it still answers when the REST server has none left."""
    import psycopg

    with psycopg.connect(os.environ["M2_PROBE_DB"], autocommit=True, options="-c default_transaction_read_only=on") as db:
        while True:
            time.sleep(0.25)
            since = asked["since"]
            if since is None or now() - since < 0.5:
                continue
            doing = db.execute("""SELECT cardinality(pg_blocking_pids(pid)) > 0 AS blocked, state, wait_event_type, wait_event, left(query, 80), count(*), round(max(extract(epoch FROM clock_timestamp() - xact_start)), 2)::text
                                  FROM pg_stat_activity WHERE pid <> pg_backend_pid() AND backend_type = 'client backend' AND state IS DISTINCT FROM 'idle' GROUP BY 1, 2, 3, 4, 5 ORDER BY 6 DESC LIMIT 12""").fetchall()
            pressure = {}
            for what in ("io", "cpu", "memory"):
                try:
                    pressure[what] = Path(f"/proc/pressure/{what}").read_text().split("\n")[0]
                except OSError:
                    pass
            write({"at": time.time(), "waiting_for": what_for, "frozen_s": round(now() - since, 2), "sessions": [list(row) for row in doing], "pressure": pressure})


def commits(asked: dict, write) -> None:
    """Once a second, one small commit: did a write wait for the disk while reads stayed fast? It touches no table.

    While it waits, ``why_frozen`` says what the database's sessions wait for."""
    import psycopg

    with psycopg.connect(os.environ["M2_PROBE_DB"], autocommit=True, options="-c synchronous_commit=on") as db:
        while True:
            time.sleep(1)
            began = asked["since"] = now()
            try:
                db.execute("SELECT pg_logical_emit_message(true, 'm2_probe', 'x')")
            except psycopg.Error as exc:  # Said, never counted as a fast one.
                write({"at": time.time(), "commit_probe_failed": type(exc).__name__, "after_s": round(now() - began, 5)})
                return
            finally:
                asked["since"] = None
            write({"at": time.time(), "commit_probe_s": round(now() - began, 5)})


def probe(url: str, table_and_row: str, path: str) -> None:
    import httpx

    out, lock = open(path, "a", buffering=1), threading.Lock()  # noqa: SIM115

    def write(row: dict) -> None:
        with lock:
            out.write(json.dumps(row) + "\n")

    threading.Thread(target=naps, args=(write, "outside"), daemon=True).start()
    asked = {"since": None}
    threading.Thread(target=why_frozen, args=(asked, write), daemon=True).start()
    writing = {"since": None}
    threading.Thread(target=why_frozen, args=(writing, write, "commit"), daemon=True).start()
    threading.Thread(target=commits, args=(writing, write), daemon=True).start()
    key = os.environ["M2_PROBE_KEY"]
    with httpx.Client(trust_env=False, headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=10) as client:
        while True:
            time.sleep(EVERY)
            began = asked["since"] = now()
            answer = client.get(f"{url}/rest/v1/{table_and_row}")
            asked["since"] = None
            write({"at": time.time(), "database_probe_s": round(now() - began, 5), "status": answer.status_code})


def layers(url: str, table_and_row: str, path: str) -> None:
    """The same row, over and over, by each way in: straight from Postgres, from its REST server, and from the gateway before that.
    Also a small write forced to disk, and how many wait for one of the REST server's connections. Which of them slows down when pages do?

    One after another in a changing order, so none always follows another. ``round`` ties one round's answers together."""
    import re
    import subprocess

    import httpx
    import psycopg

    where = subprocess.run(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}", "supabase_rest_stack"],
                           capture_output=True, text=True).stdout.split()
    table, row = table_and_row.split("?")[0], table_and_row.rsplit("eq.", 1)[1]
    key, scratch = os.environ["M2_PROBE_KEY"], open(path + ".disk", "wb", buffering=0)  # noqa: SIM115
    with (httpx.Client(trust_env=False, headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=10) as client, open(path, "a", buffering=1) as out,
          psycopg.connect(os.environ["M2_PROBE_DB"], autocommit=True, options="-c default_transaction_read_only=on") as db):
        def disk() -> None:
            scratch.seek(0)
            scratch.write(b"x" * 8192)
            os.fsync(scratch.fileno())
        ways = {"postgres": lambda: db.execute(f"SELECT to_jsonb(t) FROM {table} t WHERE id = %s", (row,)).fetchall(),
                "gateway": lambda: client.get(f"{url}/rest/v1/{table_and_row}").raise_for_status(), "disk": disk,
                **({"rest": lambda: client.get(f"http://{where[0]}:3000/{table_and_row}").raise_for_status()} if where else {})}
        names, turn = list(ways), 0
        while True:
            time.sleep(EVERY)
            turn += 1
            told: dict = {"at": time.time(), "round": turn}
            for name in names[turn % len(names):] + names[:turn % len(names)]:
                began = now()
                try:
                    ways[name]()
                    told[name] = round(now() - began, 5)
                except Exception as exc:  # noqa: BLE001 - said, and the others go on
                    told.setdefault("failed", {})[name] = f"{type(exc).__name__}: {exc}"[:120]
            if where and turn % 5 == 0:
                try:
                    said = client.get(f"http://{where[0]}:3001/metrics").text
                    told["pool"] = {k: float(v) for k, v in re.findall(r"^pgrst_db_pool_(\w+) ([\d.e+]+)$", said, re.M)}
                except httpx.HTTPError as exc:
                    told["pool"] = type(exc).__name__
            out.write(json.dumps(told) + "\n")


PARTS = ("thread_wait_s", "back_on_loop_s", "connection_wait_s", "database_wait_s", "database_cpu_s", "thread_cpu_s", "in_thread_s", "off_loop_s", "database_calls")


def middle(values: list[float], at: float = 0.5):
    values = sorted(values)
    return round(values[min(len(values) - 1, int(len(values) * at))], 5) if values else None


def told(paths: list, phases: dict[str, tuple[float, float]]) -> dict:
    """For each phase and page of the quiet lane: how long, and the parts, for every read and for the slowest tenth."""
    lines = [json.loads(line) for path in paths for line in path.read_text().splitlines()]
    out = {}
    for name, (start, end) in phases.items():
        here = [x for x in lines if start <= x["at"] < end]
        reads = [x for x in here if x.get("lane") == "quiet"]
        slow = middle([x["total_s"] for x in reads], 0.9) or 0
        pages = {}
        for x in reads:
            pages.setdefault("goal" if x["path"].endswith("/progress") else x["path"].removeprefix("/api/"), []).append(x)

        def parts(group: list[dict]) -> dict:
            mean = {p: sum(x.get(p, 0) for x in group) / len(group) for p in (*PARTS, "total_s")}
            mean["python_waiting_in_thread_s"] = mean["in_thread_s"] - mean["thread_cpu_s"] - mean["database_wait_s"] - mean["connection_wait_s"]
            mean["on_loop_s"] = mean["total_s"] - mean["off_loop_s"]
            return {"n": len(group), "p50_s": middle([x["total_s"] for x in group]), "p95_s": middle([x["total_s"] for x in group], 0.95),
                    "mean": {k: round(v, 5) for k, v in mean.items()}, "chats_open": round(sum(x["beside"]["chat"] for x in group) / len(group), 2)}
        naps_ = {who: [x["late_s"] for x in here if x.get("nap") == who] for who in ("api", "outside")}
        asked = [x["database_probe_s"] for x in here if "database_probe_s" in x]
        kept = [x["commit_probe_s"] for x in here if "commit_probe_s" in x]
        out[name] = {"all": parts(reads) if reads else None, "slowest_tenth": parts([x for x in reads if x["total_s"] >= slow]) if reads else None,
                     "pages": {k: parts(v) for k, v in pages.items()},
                     "late_waking": {who: {"n": len(v), "mean_s": round(sum(v) / len(v), 5), "p95_s": middle(v, 0.95)} for who, v in naps_.items() if v},
                     "database_probe": {"n": len(asked), "p50_s": middle(asked), "p95_s": middle(asked, 0.95), "refused": sum(1 for x in here if x.get("status", 200) != 200)},
                     "commit_probe": {"n": len(kept), "p50_s": middle(kept), "p95_s": middle(kept, 0.95), "max_s": max(kept, default=None),
                                      "failed": sum(1 for x in here if "commit_probe_failed" in x)},
                     "frozen": [x for x in here if "frozen_s" in x][:20]}
    return out


if __name__ == "__main__" and sys.argv[1] == "probe":
    probe(*sys.argv[2:])
if __name__ == "__main__" and sys.argv[1] == "layers":
    layers(*sys.argv[2:])
