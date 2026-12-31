"""The speed scorecard: what a person waits for in text, in Voice and when work is done, and where that time goes.

Every attempt is due at a fixed time, first in a quiet workspace and then in the same workspace beside a busy one. It is
timed from when it was due, and a failed, slow or unverified attempt is counted and never dropped.

* Text is timed to the first words that answer the question, not to a spinner, an acknowledgement or "Here is what I found".
* Voice is timed from the accepted final transcript, the nearest this scripted microphone has to the end of speech, to the
  first audio frame that answers. No speaker or real device is involved, so this can't pass a device requirement.
* A plan asked for aloud is timed to the first words of what would be done; it then asks, and nothing starts without a yes.
* Work is timed to the plan being ready, from approval to the first step, and from there to the result being shown as
  completed with its write confirmed. The person's own wait before approving is kept apart.

The model and the connected app are stand-ins with a fixed pace (PACE), so what the product adds is comparable between
builds and what a real provider takes is not measured. The browser isn't part of this case.
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import __main__ as j
import httpx
import psycopg

PACE = {"first": 0.4, "word": 0.02, "app": 0.15, "embed": 0.05}
SIMPLE = "Write one sentence thanking a colleague for closing a ticket."
# The question on its own is answered from the Goal's record. With more asked, or a name after it as in the load, the model and the documents are used.
TOO = " Check our documents too."
SLOW_APP_S = 2.0  # One provider call slower than this is named in the results.
MIN_SAMPLES = {"p50_s": 5, "p95_s": 20, "p99_s": 100}  # As in turn_latency_trace.PERCENTILE_MIN_SAMPLES.
ANSWERS = {"simple": re.compile(r"thank you for", re.I), "evidence": re.compile(r"approv|waiting|status|verified", re.I)}
ANSWERS["status"] = ANSWERS["evidence"]
# A question about a Goal and the documents has two parts. The Goal's may come first, from its record; this is when the documents' came.
# It is reported beside the other times and changes no score. A build that answers both at once has none.
REST = re.compile(r"in your documents too", re.I)


def spread(values: list[float]) -> dict:
    """A percentile is given only with enough attempts for it to mean something."""
    values = sorted(values)
    if not values:
        return {"n": 0}
    at = lambda q: round(values[max(0, -int(-q * len(values) // 1) - 1)], 3)  # noqa: E731
    return {"n": len(values), "min_s": round(values[0], 3), "max_s": round(values[-1], 3),
            **{name: at(q) if len(values) >= MIN_SAMPLES[name] else None for name, q in (("p50_s", 0.5), ("p95_s", 0.95), ("p99_s", 0.99))}}


def overlap(calls: list[dict], began: float, ended: float) -> float:
    """Seconds of this window with at least one of these calls under way."""
    total, reached = 0.0, began
    for low, high in sorted((max(c["at"], began), min(c.get("until") or ended, ended)) for c in calls):
        if high > reached:
            total += high - max(low, reached)
            reached = high
    return total


def waited_for(began: float, ended: float, *, request: str | None = None) -> dict:
    """Where the time of one attempt went. The stand-ins time themselves; the API's log has its database time."""
    state = j.http.get(f"{j.STUB}/_m2/state").json()
    out = {}
    for name in ("model", "apps"):
        calls = [c for c in state[name] if began <= c["at"] <= ended]
        out[f"{name}_s"], out[f"{name}_calls"] = round(overlap(calls, began, ended), 3), len(calls)
        if name == "model":  # What each call was for, to see which could overlap or go.
            out["model_timeline"] = [[round(c["at"] - began, 2), round(c.get("until", ended) - began, 2), c.get("about")] for c in calls]
        if name == "apps":
            out["slow_app_calls"] = [c for c in calls if c["until"] - c["at"] > SLOW_APP_S]
    if request:
        for line in (j.OUT / "api.log").read_text(errors="replace").splitlines():
            if request in line and (found := re.search(r" (stream \w+|\d{3}) [\d.]+ms db=([\d.]+)ms/(\d+)", line)):
                out["db_s"], out["db_calls"] = round(float(found[2]) / 1000, 3), int(found[3])  # The last line is the whole answer.
    return out


def steps(lines: list[str]) -> dict:
    """How long each step of choosing a route and of gathering context took (ECO-002, ECO-003), from the API's own timers.
    Everything the API did in this time counts, the busy workspace's chats too: the lines name no customer. Work cut off by the
    spoken answers' time limit counts as not ok."""
    took: dict = {}
    for line in lines:
        if found := re.search(r"eco00([23])_\w+_stage stage=(\w+) outcome=(\w+) duration_ms=([\d.]+)", line):
            took.setdefault(("routing", "context")[found[1] == "3"], {}).setdefault(found[2], []).append((found[3], float(found[4]) / 1000))
    return {kind: {step: {**spread([s for how, s in got if how == "ok"]), "not_ok": sum(how != "ok" for how, _ in got)}
                   for step, got in sorted(by.items())} for kind, by in took.items()}


def logged() -> list[str]:
    return (j.OUT / "api.log").read_text(errors="replace").splitlines()


def routed(since: int) -> dict:
    """The routes' own times. The API answers first and writes its log from a queue, so the last line may be a moment behind."""
    for _ in range(100):
        took = steps(logged()[since:])
        if took.get("routing", {}).get("route_total", {}).get("n", 0) >= ROUTED:
            break
        time.sleep(0.1)
    return took


def text(case: dict, kind: str, trace: bool = True) -> dict:
    request, began = f"speed-{uuid4().hex}", time.time()
    out: dict = {"useful_s": None, "complete_s": None, "first_text_s": None, "first_byte_s": None}
    said, finished = "", False
    try:
        with httpx.stream("POST", j.server() + "/api/assistant/chat", timeout=30, trust_env=False,
                          headers={"Authorization": "Bearer " + case["requester"]["token"], "x-org-id": case["org"], "x-request-id": request},
                          json={"messages": [{"role": "user", "content": case.get("ask") or (SIMPLE if kind == "simple" else j.ASK)
                                             + case.get("more", TOO if kind == "evidence" else "")}],
                                "conversation_id": str(uuid4()), "org_id": case["org"]}) as answer:
            out["status"] = answer.status_code
            for line in answer.iter_lines():
                now = round(time.time() - began, 3)
                out["first_byte_s"] = out["first_byte_s"] or now
                if line == "data: [DONE]":
                    finished = True
                if not line.startswith("data: {"):
                    continue
                event = json.loads(line[6:])
                if event.get("type") == "error":
                    out["error"] = str(event)[:300]
                # What the person is shown it is doing, and when.
                doing = event.get("toolName") if event.get("type") == "tool-input-available" else ((event.get("data") or {}).get("userStatus") or {}).get("label") \
                    if event.get("type") == "data-intelligence" else None
                if doing:
                    out.setdefault("shown", []).append([now, doing])
                if event.get("type") == "text-delta" and event.get("delta"):
                    said += event["delta"]
                    out["first_text_s"] = out["first_text_s"] or now
                    if out["useful_s"] is None and ANSWERS[kind].search(said):
                        out["useful_s"] = now
                    if kind == "evidence" and "rest_s" not in out and REST.search(said):
                        out["rest_s"] = now
                    out["last_text_s"] = now
    except httpx.TimeoutException:
        out["status"] = "timed out"
    except httpx.HTTPError as lost:
        out["status"] = type(lost).__name__
    ended = time.time()
    out["complete_s"] = round(ended - began, 3) if finished else None
    out["said"] = said[:400]
    out["good"] = out["status"] == 200 and finished and out["useful_s"] is not None and "error" not in out
    if not trace:
        return out
    time.sleep(0.2)  # The API writes its last line just after the last byte.
    return {**out, "waited_for": waited_for(began, ended, request=request)}


def voice(case: dict) -> dict:
    began = time.time()
    try:
        turn = j.speak({**case, "conversation": str(uuid4())}, j.ASK + TOO, wait=30)
    except Exception as lost:  # noqa: BLE001 - whatever went wrong, the attempt is counted
        return {"good": False, "status": f"{type(lost).__name__}: {lost}"[:200], "waited_for": waited_for(began, time.time())}
    audio = [e for e in j.heard(began, turn["conversation"]) if e["event"] == "first_audio_frame_ready"]
    useful = next((e["at"] for e in audio if ANSWERS["evidence"].search(e["text"])), None)
    accepted = turn["accepted_at"]
    after = lambda at: None if at is None or accepted is None else round(at - accepted, 3)  # noqa: E731
    ended = useful or time.time()
    return {"rest_audio_s": after(next((e["at"] for e in audio if REST.search(e["text"])), None)), "useful_audio_s": after(useful), "first_audio_s": after(turn["first_audio_at"]), "last_audio_s": after(audio[-1]["at"] if audio else None),
            "said": turn["spoken"][:400], "status": "answered" if useful else "no answer heard",
            "good": useful is not None and not turn["errors"], "waited_for": waited_for(accepted or began, ended)}


def spoken_plan(case: dict) -> dict:
    """Asked aloud to start a saved Goal, Voice says what it would do and asks first. Timed to that, not to "One moment." Nobody says yes."""
    began = time.time()
    try:
        turn = j.speak({**case, "conversation": str(uuid4())}, j.START, wait=30)
    except Exception as lost:  # noqa: BLE001 - whatever went wrong, the attempt is counted
        return {"good": False, "status": f"{type(lost).__name__}: {lost}"[:200], "waited_for": waited_for(began, time.time())}
    audio = [e for e in j.heard(began, turn["conversation"]) if e["event"] == "first_audio_frame_ready"]
    plan, asked = (next((e["at"] for e in audio if said in e["text"]), None) for said in ("I'll start the goal", "Reply yes to"))
    accepted = turn["accepted_at"]
    after = lambda at: None if at is None or accepted is None else round(at - accepted, 3)  # noqa: E731
    nothing_started = not j.runs_of(case)
    return {"plan_audio_s": after(plan), "first_audio_s": after(turn["first_audio_at"]), "last_audio_s": after(asked), "said": turn["spoken"][:400],
            "status": "a run was started" if not nothing_started else "answered" if plan and asked else "no plan heard",
            "good": plan is not None and asked is not None and nothing_started and not turn["errors"], "waited_for": waited_for(accepted or began, plan or time.time())}


def timeline(run: str, approved: float, seen: float) -> list:
    """What happened between approval and the shown result, in seconds after the approval."""
    state = j.http.get(f"{j.STUB}/_m2/state").json()
    after = lambda at: None if at is None else round(at - approved, 2)  # noqa: E731
    steps = j.rows("""SELECT step_id, extract(epoch FROM started_at)::float AS at, extract(epoch FROM completed_at)::float AS until
        FROM workflow_steps WHERE run_id=%s""", run)
    return sorted([[after(s["at"]), after(s["until"]), "step " + s["step_id"]] for s in steps if s["at"]]
                  + [[after(c["at"]), after(c.get("until")), f"app {c['method']} {c['path']}"] for c in state["apps"] if approved <= c["at"] <= seen]
                  + [[after(c["at"]), after(c.get("until")), "model " + (c.get("refused") or "answered")] for c in state["model"] if approved <= c["at"] <= seen])


def work(case: dict) -> dict:
    """One saved Goal: its plan checked again, started, approved by someone else after a fixed wait, and read back."""
    who, org = case["requester"], case["org"]
    j.reset_ticket()
    began = time.time()
    out: dict = {"good": False, "status": "not finished"}
    try:
        case["revision"] = j.prepare_plan(case["goal"], org, case["connector"], who)
        out["plan_ready_s"] = round(time.time() - began, 3)
        started = time.time()
        j.call("POST", f"/api/goals/objectives/{case['goal']}/execute", who, org=org, body={"revisionId": case["revision"]})
        run = j.runs_of(case)[0]["run_id"]
        out["start_s"] = round(time.time() - started, 3)
        time.sleep(j.HUMAN_WAIT)
        approved = time.time()
        out["human_wait_s"] = round(approved - started - out["start_s"], 3)
        j.call("POST", f"/api/approvals/{run}/approve", case["reviewer"], org=org, body={})
        shown = j.until("the result to be shown", 60, lambda: (r := j.call(
            "GET", f"/api/runs/{run}", who, org=org, ok=None)).status_code == 200 and r.json()["run"]["status"] in j.STOPPED and r.json()["run"], 0.05)
        seen = time.time()
        first = j.first_step_started(run)
        receipts, writes = j.receipts_of(case), j.writes_of(case)
        out.update(status=shown["status"], approval_to_first_action_s=round(first - approved, 3), first_action_to_result_s=round(seen - first, 3),
                   machine_s=round(seen - approved + out["plan_ready_s"] + out["start_s"], 3), writes=len(writes),
                   receipts=[r["status"] for r in receipts], charges={t: len(c) for t, c in j.charges_of(case).items()})
        # Finished means the change was made once and its receipt confirms it, not that the run stopped.
        out["good"] = shown["status"] == "completed" and len(writes) == 1 and out["receipts"] == ["completed"]
        out["waited_for"], out["timeline"] = waited_for(approved, seen), timeline(run, approved, seen)
    except (SystemExit, AssertionError, httpx.HTTPError, IndexError) as lost:
        out["status"] = f"{type(lost).__name__}: {lost}"[:300]
        out["waited_for"] = waited_for(began, time.time())
    return out


def phase(answering: dict, goals: list[dict], counts: dict) -> dict:
    """The same clock in both phases. Each kind has a lane, one after the other, so model calls belong to one attempt."""
    lanes: list[tuple[str, float, int, Callable]] = [
        ("text_simple", 4, counts["text"], lambda _n: text(answering, "simple")), ("text_evidence", 8, counts["text"], lambda _n: text(answering, "evidence")),
        ("text_status", 4, counts["text"], lambda _n: text(answering, "status")),
        ("voice_evidence", 10, counts["voice"], lambda _n: voice(answering)),
        ("voice_plan", 10, len(goals), lambda n: spoken_plan(goals[n])), ("approved_work", 20, len(goals), lambda n: work(goals[n]))]
    out = {}
    for name, every, times, one in lanes:
        began, got = time.time(), []
        for n in range(times):
            due = began + n * every
            time.sleep(max(0, due - time.time()))
            late = round(time.time() - due, 3)
            got.append({"late_s": late, **one(n)})
        out[name] = got
        j.EVIDENCE.setdefault("speed_attempts", {}).setdefault(str(len(j.EVIDENCE.get("speed_phases", []))), {})[name] = got
        j.save()
        print(name, json.dumps(card(got)), flush=True)
    return out


ROUTED = 25  # Enough for a p95 (MIN_SAMPLES).
LEGS = ("first_byte_s", "first_text_s", "useful_s", "complete_s", "first_audio_s", "useful_audio_s", "plan_audio_s", "last_audio_s", "rest_s", "rest_audio_s", "plan_ready_s", "start_s",
        "human_wait_s", "approval_to_first_action_s", "first_action_to_result_s", "machine_s")


def card(got: list[dict]) -> dict:
    """Times come from good attempts; how many weren't is beside them. An attempt sent late is late by that much for the person too."""
    good = [g for g in got if g["good"]]
    stages = sorted({k for g in good for k in g["waited_for"] if k not in ("slow_app_calls", "model_timeline")})
    return {"attempts": len(got), "good": len(good), "sent_late": sum(g["late_s"] > 0.1 for g in got),
            "timed_out": sum("timed out" in str(g["status"]) for g in got), "not_good": [g["status"] for g in got if not g["good"]],
            "slow_app_calls": sum(len(g["waited_for"].get("slow_app_calls", [])) for g in got),
            "legs": {leg: spread([g[leg] + (g["late_s"] if leg != "human_wait_s" else 0) for g in good if g.get(leg) is not None])
                     for leg in LEGS if any(g.get(leg) is not None for g in good)},
            "waited_for": {k: spread([g["waited_for"][k] for g in good if k in g["waited_for"]]) for k in stages}}


def documents(case: dict) -> None:
    """One document for everybody and one kept to a single agent, both about what is asked. Saved where the app saves them, so a search that looks anywhere else finds neither."""
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        db.execute("INSERT INTO departments (org_id, name) VALUES (%s, 'Payroll')", (case["org"],))
        agent = db.execute("INSERT INTO agents (org_id, name, department) VALUES (%s, 'Payroll helper', 'Payroll') RETURNING id", (case["org"],)).fetchone()[0]
        for environment in ("production",):
            for paper, owner in (("PAPER-SHARED", None), ("PAPER-KEPT", agent)):
                source = db.execute("INSERT INTO rag_sources (org_id, title, type, environment, agent_id) VALUES (%s, %s, 'manual', %s, %s) RETURNING id",
                                    (case["org"], paper, environment, owner)).fetchone()[0]
                document = db.execute("INSERT INTO rag_documents (org_id, source_id, title, environment) VALUES (%s, %s, %s, %s) RETURNING id",
                                      (case["org"], source, paper, environment)).fetchone()[0]
                chunk = db.execute("INSERT INTO rag_chunks (org_id, document_id, source_id, content, chunk_index, environment) VALUES (%s, %s, %s, %s, 0, %s) RETURNING id",
                                   (case["org"], document, source, f"{paper}: how each goal is doing is reviewed on Fridays. {j.ASK} {SIMPLE}", environment)).fetchone()[0]
                db.execute("INSERT INTO rag_embeddings (chunk_id, org_id, embedding, model_version, environment) VALUES (%s, %s, %s::vector, 'stand-in', %s)",
                           (chunk, case["org"], str([round(1536 ** -0.5, 6)] * 1536), environment))


SEARCH_FAILED = ("unified_retrieval_knowledge_skipped", "rag embedding unavailable", "rag dimension mismatch")


def searches(lines: list[str]) -> dict:
    """Document searches that came to nothing because something failed. One cut off by the spoken answers' time limit writes none of these."""
    return {k: sum(k in line for line in lines) for k in SEARCH_FAILED}


def papers(since: float) -> dict:
    """In how many requests to the model each document was, and by who had asked: "" if the request doesn't say, "a+b" if it carries both."""
    calls = [c for c in j.http.get(f"{j.STUB}/_m2/state").json()["model"] if c["at"] >= since]
    names = ("PAPER-SHARED", "PAPER-KEPT")
    return {**{k: sum(k in c.get("papers", []) for c in calls) for k in names},
            **{k + " by": dict(Counter("+".join(c.get("askers", [])) for c in calls if k in c.get("papers", []))) for k in names}}


def let_in(case: dict, person: dict) -> None:
    """Makes them one of the people of the restricted document's agent: a member of its department."""
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        db.execute("INSERT INTO department_members (department_id, user_id) SELECT id, %s FROM departments WHERE org_id = %s AND name = 'Payroll'",
                   (person["id"], case["org"]))


def quiet_model() -> None:
    """Until what an answer left running has made its last request to the model, so the next person's requests are their own."""
    count, still = -1, 0
    for _ in range(60):
        now = len(j.http.get(f"{j.STUB}/_m2/state").json()["model"])
        count, still = now, still + 1 if now == count else 0
        if still >= 6:
            return
        time.sleep(0.5)
    raise AssertionError("requests to the model went on after the answer")


def who_reads(case: dict) -> dict:
    """The same question, word for word, from two ordinary members: first one of the restricted document's department, who may read
    it, then one who isn't and may not. That order, so anything kept from the first answer would show in the second. By meaning
    and, with that down, by word; each with its own question, so the second can't use what the first kept. Both are worded as one
    plain question: "Keep it brief" made the product ask what "it" was."""
    insider, member = j.person("member"), j.person("member")
    with psycopg.connect(j.CONFIG["DB_URL"]) as db:
        for who in (insider, member):
            db.execute("INSERT INTO organization_members (org_id, user_id, role) VALUES (%s, %s, 'member')", (case["org"], who["id"]))
    let_in(case, insider)
    out: dict = {}
    for search, fault, ending in (("by_meaning", None, "so far?"), ("by_word", "no_embeddings", "now?")):
        j.http.post(f"{j.STUB}/_m2/fault", json={"mode": fault})
        for name, who in (("insider", insider), ("member", member)):
            quiet_model()
            began, seen = time.time(), len(logged())
            answer = text({**case, "requester": who, "ask": f"{j.ASK[:-1]} {ending}{TOO}"}, "evidence", trace=False)
            quiet_model()
            failed = searches(logged()[seen:])
            out[f"{search}, {name}"] = {**papers(began), "answered": answer["good"], "said": answer["said"], "failed": failed, "searches_by_word_only": failed["rag dimension mismatch"]}
    j.http.post(f"{j.STUB}/_m2/fault", json={"mode": None})
    return out


def readers_are_right(read: dict) -> bool:
    """The shared document must reach the model each time, or nothing was tested."""
    return len(read) == 4 and all(r["answered"] and r["PAPER-SHARED"] > 0 and (r["PAPER-KEPT"] > 0) == who.endswith("insider")
                                  and (r["searches_by_word_only"] > 0) == who.startswith("by_word") for who, r in read.items())


def kept_from_members(papers_: dict) -> bool:
    """Nothing asked by a member outside the department, or by nobody known, carried the restricted document."""
    return not any(set(who.split("+")) & {"member", ""} for who in papers_["PAPER-KEPT by"])


def asked(case: dict) -> dict:
    began = time.time()
    answer = j.http.post(f"{j.server()}/api/intelligence/ask", json={"question": j.ASK}, timeout=60,
                         headers={"Authorization": "Bearer " + case["requester"]["token"], "x-org-id": case["org"]})
    return {"status": answer.status_code, "s": round(time.time() - began, 3), **({} if answer.status_code == 200 else {"body": answer.text[:300]})}


def speed(stack, goals: int) -> None:
    counts = {"text": 20, "voice": 20}
    with ThreadPoolExecutor(4) as pool:
        cases = list(pool.map(lambda _: j.saved_goal(), range(2 * goals + 2)))
    alone, beside, (loud, answering) = cases[:goals], cases[goals:-2], cases[-2:]
    for case in cases:
        j.use_up_the_allowance(case)
    j.call("POST", f"/api/goals/objectives/{answering['goal']}/execute", answering["requester"], org=answering["org"],
           body={"revisionId": answering["revision"]})  # Waiting for approval throughout, which is what the evidence questions are about.
    j.http.post(f"{j.STUB}/_m2/pace", json=PACE)
    result = j.EVIDENCE["speed"] = {
        "label": "Synthetic, on one CI machine. Not a device, provider, capacity or acceptance result.", "stand_in_pace_s": PACE,
        "not_measured_here": ["browser", "speaker and microphone", "real model and app time", "Voice interruption"]}
    documents(answering)
    text(answering, "simple")  # Once each before the clock starts, so neither phase pays for a cold start.
    text(answering, "evidence")
    seen, began = len(logged()), time.time()
    result["alone"] = {name: card(got) for name, got in phase(answering, alone, counts).items()}
    result["searches"] = {"alone": {**searches(logged()[seen:]), **papers(began)}}
    result["steps"], seen = {"alone": steps(logged()[seen:])}, len(logged())
    # Chat and Voice answers don't go through the long router (ECO-002) or its context assembly (ECO-003). The administrators' question does.
    result["ask_intelligence"] = [asked(answering) for _ in range(ROUTED)]
    result["steps"]["ask_intelligence"], seen = routed(seen), len(logged())
    j.EVIDENCE["speed_phases"] = ["alone"]
    seconds = 8 * counts["text"] + 8 * counts["text"] + 10 * counts["voice"] + 30 * goals + 3 * ROUTED + 30
    reads, runs = j.busy_work(loud, seconds)
    with reads, runs:
        time.sleep(3)
        began = time.time()
        result["beside_busy"] = {name: card(got) for name, got in phase(answering, beside, counts).items()}
        read = papers(began)
        # The same questions while the other workspace is busy. Its own work never takes the long router.
        asks, result["ask_intelligence_beside_busy"] = len(logged()), [asked(answering) for _ in range(ROUTED)]
        result["steps"]["ask_intelligence_beside_busy"] = routed(asks)
        result["still_busy_after_asks"] = time.time() < began + seconds - 3
    result["steps"]["beside_busy"] = steps(logged()[seen:asks])
    result["searches"]["beside_busy"] = {**searches(logged()[seen:asks]), **read}
    result["busy"] = {**reads.told(), **runs.told()}
    result["who_reads"] = who_reads(answering)  # Last, because it takes the embeddings away.
    j.save()
    print(json.dumps(result, indent=1), flush=True)
    both = [result[p] for p in ("alone", "beside_busy")]
    j.check("every_attempt_was_counted", all(p[k]["attempts"] == n for p in both for k, n in (
        ("text_simple", counts["text"]), ("text_evidence", counts["text"]), ("text_status", counts["text"]), ("voice_evidence", counts["voice"]), ("voice_plan", goals), ("approved_work", goals))), both)
    names = ("ask_intelligence", "ask_intelligence_beside_busy")
    j.check("the_router_and_its_context_were_timed", result["still_busy_after_asks"] and all(a["status"] == 200 for n in names for a in result[n]) and all(
        result["steps"][n].get(k, {}).get(t, {}).get("n") == ROUTED for n in names for k, t in (("routing", "route_total"), ("context", "context_assembly_total"))),
        [[result[n], result["steps"][n]] for n in names])
    # A search that fails leaves the answer without documents, and nothing else in it says so.
    j.check("answers_searched_the_documents", all(p["PAPER-SHARED"] and not any(n for k, n in p.items() if not k.startswith("PAPER")) for p in result["searches"].values()),
            result["searches"])
    # The questions above are the workspace owner's, which isn't what this is about. These are two ordinary members'.
    j.check("a_restricted_document_reached_only_who_may_read_it", readers_are_right(result["who_reads"]), result["who_reads"])
    j.check("every_text_and_voice_question_was_answered", all(p[k]["good"] == p[k]["attempts"] for p in both for k in (
        "text_simple", "text_evidence", "text_status", "voice_evidence", "voice_plan")), [{k: p[k]["not_good"] for k in p} for p in both])
    # While the documents are being read the person is told so, and not that the whole question was answered.
    waits = [a for p in j.EVIDENCE["speed_attempts"].values() for a in p["text_evidence"] if a["good"]]
    j.check("a_wait_for_the_documents_is_shown", bool(waits) and all(any(at < a["rest_s"] and "context" in doing for at, doing in a["shown"]) for a in waits if "rest_s" in a),
            [a.get("shown") for a in waits][:3])
    j.check("every_approved_goal_made_one_confirmed_change", all(p["approved_work"]["good"] == goals for p in both), [p["approved_work"]["not_good"] for p in both])
    j.check("the_busy_workspace_kept_its_schedule", all(
        b["completed"] - b["unfinished_when_the_schedule_ended"] >= 0.95 * b["scheduled"] for b in result["busy"].values()), result["busy"])
