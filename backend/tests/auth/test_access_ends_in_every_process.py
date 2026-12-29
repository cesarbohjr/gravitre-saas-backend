"""Somebody loses access through one server process, and every other process stops letting them in.

Real Redis and real separate processes, each with its own memory. Only the membership lookup is a stand-in: a file that both
processes read, so what they answer from memory and what they ask for can be told apart.
"""
from __future__ import annotations

import shutil
import socket
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(shutil.which("redis-server") is None, reason="needs redis-server")

PROCESS = '''
import sys, time
from app.auth import access_news, org_context_cache as memory
from app.core import org_state_cache
members, url = sys.argv[1], sys.argv[2]
access_news.start_access_news(url)
def enter(who):
    """What get_org_context does: use what is remembered, or ask and remember."""
    known = memory.get_cached_org_context(who, "ws")
    if known is None:
        epoch, there = memory.org_context_epoch(), who in open(members).read().split()
        memory.set_cached_org_context(who, "ws", org_id="ws" if there else None, forbidden=not there, epoch=epoch)
        return ("in" if there else "out") + " asked"
    return ("out" if known[1] else "in") + " remembered"
for line in sys.stdin:
    what, _, who = line.strip().partition(" ")
    if what == "enter": said = enter(who)
    elif what == "removed": said = str(org_state_cache.invalidate_org_and_users("ws", [who]))
    elif what == "deleted": said = str(memory.forget_org_context_of_org("ws"))
    elif what == "in-touch": said = str(access_news.may_use_what_is_remembered())
    print("=>", said, flush=True)
'''


class Server:
    def __init__(self, members, url):
        self.run = subprocess.Popen([sys.executable, "-c", PROCESS, str(members), url], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def __call__(self, line):
        self.run.stdin.write(line + "\n")
        self.run.stdin.flush()
        for said in self.run.stdout:  # Log lines come out here too.
            if said.startswith("=> "):
                return said[3:].strip()
        raise AssertionError("the process ended")


def until(true, seconds=15):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end
        time.sleep(0.02)


@pytest.fixture
def world(tmp_path):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]

    def redis_server():
        return subprocess.Popen(["redis-server", "--port", str(port), "--bind", "127.0.0.1", "--save", "", "--appendonly", "no"], cwd=tmp_path, stdout=subprocess.DEVNULL)
    members, started = tmp_path / "members", [redis_server()]
    members.write_text("ana ben")
    servers = [Server(members, f"redis://127.0.0.1:{port}/0") for _ in range(2)]
    for server in servers:
        until(lambda: server("in-touch") == "True")
    try:
        yield members, servers, started, redis_server
    finally:
        for one in (*[s.run for s in servers], *started):
            one.kill()
            one.wait()


@pytest.mark.parametrize("how", ["removed ana", "deleted"])
def test_the_other_process_forgets_at_once(world, how):
    members, (first, second), *_ = world
    for server in (first, second):
        assert [server("enter ana"), server("enter ana")] == ["in asked", "in remembered"]
    members.write_text("ben")
    assert second("enter ana") == "in remembered"  # Nobody has been told yet; this is what used to last 20 seconds.
    first(how)
    began = time.monotonic()
    until(lambda: second("enter ana").startswith("out"), 1)
    assert time.monotonic() - began < 0.5
    assert first("enter ana").startswith("out")


def test_a_process_out_of_touch_asks_every_time_and_forgets_everything_once_back(world):
    members, (first, second), started, redis_server = world
    assert second("enter ana") == "in asked"
    started[0].kill()
    started[0].wait()
    members.write_text("ben")
    first("removed ana")  # Can't be told.
    until(lambda: second("in-touch") == "False", 4)
    assert second("enter ana") == "out asked"
    members.write_text("ana ben")
    assert second("enter ana") == "in asked"
    started.append(redis_server())
    until(lambda: second("in-touch") == "True")
    assert [second("enter ana"), second("enter ana")] == ["in asked", "in remembered"]
