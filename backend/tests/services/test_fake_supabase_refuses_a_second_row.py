"""The stand-in database must refuse a second row with the same id even when two threads insert at once.

Voice relies on that: the full reply and the "not heard" version of it are written side by side under one id. The stand-in
checked and added without a lock, so now and then it kept both, and a Voice test failed for something Postgres can't do.
"""
from __future__ import annotations

import sys
import threading

from tests.support.fake_supabase import FakeAPIError, FakeSupabase


def test_two_threads_never_both_store_one_id():
    before = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for _ in range(1000):
            database, together, refused = FakeSupabase(), threading.Barrier(2), []

            def put(text):
                together.wait()
                try:
                    database.table("messages").insert([{"id": f"asked-{text}"}, {"id": "reply", "content": text}]).execute()
                except FakeAPIError as error:
                    refused.append(error.code)

            threads = [threading.Thread(target=put, args=(text,)) for text in ("full", "not heard")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            assert refused == ["23505"] and len(database.tables["messages"]) == 2
    finally:
        sys.setswitchinterval(before)
