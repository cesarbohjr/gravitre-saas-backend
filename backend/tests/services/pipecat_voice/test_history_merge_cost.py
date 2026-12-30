"""Joining a long conversation puts each message in spoken form once, and joins it exactly as comparing one by one does."""
from __future__ import annotations

import random

from app.services.pipecat_voice import llm_context_utils as u

SAID = ["Where does it stand?", "Stop.", "It cost $1,250 on 15 Mar.", "It cost 1,250 dollars", "40% is done, and 3 tickets are left.", "", "Go on"]


def one_by_one(durable: list[dict], socket: list[dict], limit: int = 48) -> list[dict]:
    """The same rule, comparing each pair on its own."""
    seed, live = ([{k: v for k, v in m.items() if k != "_live"} for m in durable if bool(m.get("_live")) is kind] for kind in (False, True))
    if not live:
        return (seed + socket)[-limit:]
    at, last = 0, -1
    for i, message in enumerate(socket):
        found = next((j for j in range(at, len(live)) if u._same_message(message, live[j])), None)
        if found is not None:
            at, last = found + 1, i
    return (seed + live + socket[last + 1 :])[-limit:]


def test_it_joins_as_comparing_one_by_one_does():
    pick = random.Random(7)

    def rows(most: int) -> list[dict]:
        out = []
        for _ in range(pick.randint(0, most)):
            text = pick.choice(SAID)
            out.append({"role": pick.choice(["user", "assistant"]), "content": text[: pick.choice([len(text), len(text) // 2])]})
        return out

    for _ in range(300):
        durable = rows(3) + [{**m, "_live": True} for m in rows(9)]
        socket = rows(9)
        assert u.merge_durable_and_socket_history(durable, socket) == one_by_one(durable, socket)


def test_each_message_is_converted_once_however_long_it_gets(monkeypatch):
    converted: list[str] = []
    real = u._norm_spoken
    monkeypatch.setattr(u, "_norm_spoken", lambda text: converted.append(text) or real(text))
    live = [{"role": "assistant", "content": f"What was heard {n}", "_live": True} for n in range(48)]
    socket = [{"role": "assistant", "content": f"One moment. A reply cut off {n}"} for n in range(60)]
    u.merge_durable_and_socket_history(live, socket)
    assert len(converted) == len(set(converted)) == 108
