"""External stand-ins for the M2 journey, in a process that outlives the server.

* Freshservice behind Nango: the existing M1 fixture, with one hook that holds the
  provider's answer after the write is applied, and these faults: "down" (every provider
  call answers 503), "down_before_write" (the same, once the last read before the write is served), "down_after_write"
  (the same, once a write has been applied and read back), "revoked"
  (the app's owner took back access: the connection is gone), "applied_then_silent" (the write is applied and never answered) and
  "silent" (the write is received, never applied and never answered). "no_analysis" leaves the app alone: the model doesn't
  answer the Play's own analysis step.
* The language model: an OpenAI-compatible endpoint with fixed rules. It may only
  choose a product tool from the words it was given; it holds no Goal, run or
  approval identity and never sees the fixture's state.
* The words a person says, by conversation.
"""
from __future__ import annotations

import base64
import json
import random
import re
import struct
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from tests.e2e import nango_freshservice_fixture_server as fixture

HOLD = {"armed": False, "engaged": threading.Event(), "release": threading.Event(), "reading": threading.Event(), "read_on": threading.Event()}
FAULT: dict = {"mode": None, "seen": [], "release": threading.Event()}
SAY: dict[str, list[str]] = defaultdict(list)
MODEL: list[dict] = []
TIMES: list[float] = []
# How long the model takes to its first word and for each word after it, and an app for each answer. Nothing by default;
# the speed case sets them, so what the product adds can be told apart from what it waits for.
PACE = {"first": 0.0, "word": 0.0, "app": 0.0, "embed": 0.0}


def embedded(text: str, size: int) -> list[float]:
    """The same text always gets the same unit-length numbers; they carry no meaning."""
    draw = random.Random(text)
    raw = [draw.gauss(0, 1) for _ in range(size)]
    length = sum(v * v for v in raw) ** 0.5
    return [v / length for v in raw]


APPS: list[dict] = []
# A HubSpot account: the fields its deals have, its one deal, each change that was sent to it, and its notes.
CRM: dict = {"deals": {}, "sent_each": [], "fields": [{"name": "amount", "label": "Amount", "type": "number", "fieldType": "number", "hubspotDefined": True},
                        {"name": "deal_age", "label": "Deal age", "type": "number", "calculated": True, "hubspotDefined": False}],
             "deal": {"amount": "100", "deal_age": "4"}, "sent": [], "notes": [], "down": False, "companies": [], "tasks": []}
# One Salesforce opportunity. The customer added two of its fields; the last one is worked out by the app.
DEAL = "006000000000001AAA"
SALES: dict = {"sent": [], "record": {"Id": DEAL, "Name": "Acme renewal", "Amount": 100.0, "Renewal_Tier__c": None, "Hold_Reason__c": "Legal", "Notes__c": "Keep", "Score__c": 4.0},
               "fields": [{"name": "Amount", "label": "Amount", "type": "currency", "custom": False, "createable": True, "updateable": True},
                          {"name": "Renewal_Tier__c", "label": "Renewal tier", "type": "picklist", "custom": True, "createable": True, "updateable": True, "restrictedPicklist": True,
                           "picklistValues": [{"value": "Gold", "label": "Gold", "active": True}, {"value": "Bronze", "label": "Bronze", "active": False}]},
                          {"name": "Hold_Reason__c", "label": "Hold reason", "type": "string", "custom": True, "createable": True, "updateable": True},
                          {"name": "Notes__c", "label": "Notes", "type": "string", "custom": True, "createable": True, "updateable": True},
                          {"name": "Score__c", "label": "Score", "type": "double", "custom": True, "createable": False, "updateable": False, "calculated": True}]}
# A Confluence space: two open pages, and one under a folder that only some people may view, or not. "space": who can see the space. "down": it won't say who may view what.
WIKI: dict = {"limited": ["f1"], "people": {"someone": ""}, "space": ["someone"], "down": False, "pages": {"1": ["Delivery hours", "Amber parcels are signed for at the desk", None], "2": ["Night shift", "Cobalt lamps stay on overnight", None],
                                                         "3": ["Salary bands", "Indigo bands start at level four", ["folder", "f1"]]}}
# Two pages and a list of pages in Notion, and solved tickets in Zendesk. "gone": put in the trash there, or deleted.
NOTION: dict = {"gone": [], "lists": {"d1": ["n2"]}, "pages": {"n1": ["Spring campaign", "Fuchsia banners run for two weeks"], "n2": ["Loading bay", "Ochre trolleys return by the east door"]}}
TICKETS: dict = {"gone": {}, "solved": {"501": ["Parcel arrived open", "Crimson seals mean the parcel was opened and may be sent back free"]}}
SINCE = datetime.now(timezone.utc).isoformat()
# What a whole company's apps answer when everything is asked for: deals, opportunities, tickets. "down": the ones that don't answer.
BUSINESS: dict = {"hubspot": [], "salesforce": [], "zendesk": [], "people": [], "stripe": {"subscriptions": [], "invoices": []}, "odoo": {"sale.order": [], "sale.order.line": [], "stock.picking": [], "stock.move": [], "stock.quant": []}, "down": [], "slow": 0, "asked": []}
ADS: dict = {"campaigns": {}, "days": [], "moved": []}  # Campaigns by number, with their daily budgets; what each spent per day; each change asked for.
SOBJECT = "/salesforce/services/data/v59.0/sobjects/Opportunity"


def about(messages: list) -> str:
    """What a call is for: the start of its own instructions, after the safety rules every call begins with."""
    parts = (text_of(messages[0]).rsplit("the request is not permitted.", 1)[-1], text_of(messages[-1]).rsplit("<untrusted_input>", 1)[-1])
    return " | ".join(" ".join(part.split())[:90] for part in parts)


def text_of(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    return "\n".join(p.get("text", "") for p in content or [] if isinstance(p, dict))


def decide(body: dict) -> tuple[str | None, dict | None]:
    """(reply text, tool call). The rule set is the whole of the stand-in's judgement."""
    messages = body.get("messages") or []
    tools = {t["function"]["name"] for t in body.get("tools") or [] if t.get("type") == "function"}
    spoken = next((text_of(m) for m in reversed(messages) if m.get("role") == "user"), "")
    if live := re.search(r"(?:^|\n)USER MESSAGE:\n(.+)", spoken):  # The live path puts its context first, in the same message.
        spoken = live[1]
    if re.match(r"(Task:\s*)?write one sentence thanking", spoken, re.I) and not body.get("response_format"):  # Needs no evidence.
        return "Thank you for closing that ticket so quickly; it kept the whole team moving.", None
    if "Explain the proposed budget move" in spoken and not body.get("response_format"):  # Needs no more than what came before it.
        return "Brand gives part of its daily budget to Search. The total stays the same.", None
    if not tools:
        # Utility prompts: "I don't know the entity" and "I have no objection".
        if "entity_type=unknown" in spoken:
            return json.dumps({"entity_type": "unknown", "entity_id": "unknown"}), None
        if '{"passed": bool' in spoken:
            return json.dumps({"passed": True, "issues": [], "revised_answer": None}), None
        if '{"is_valid": true/false' in spoken:
            return json.dumps({"is_valid": True, "issues": [], "confidence": 1.0, "revised_answer": None}), None
        if "You judge whether retrieved evidence is sufficient to answer" in spoken:
            if "Larkspur" in spoken and "Larkspur has these links" not in spoken:  # Only the connected tools' records know it.
                return json.dumps({"stance": "ambiguous", "keep": [], "reason": "Nothing names it.", "gaps": ["Larkspur"], "confidence": 1.0}), None
            return json.dumps({"stance": "correct", "keep": [], "reason": "It names what was asked.", "gaps": [], "confidence": 1.0}), None
        if "Extract goal and constraints" in spoken:
            return json.dumps({"goal": "", "constraints": []}), None
        if '{"refined_query":' in spoken:  # The search query is the question as asked.
            asked = re.search(r"Latest user message:\n(.*?)\n\nRespond with JSON", spoken, re.S)
            return (json.dumps({"refined_query": asked.group(1)}) if asked else None), None
        # Answered with nothing to add. Left unanswered three times over, these would stop the product calling the model at all.
        if "Generate exactly 3 follow-up questions" in spoken:
            return "[]", None
        if '"department_raw":' in spoken and "Rule guess:" in spoken:
            return json.dumps({"industry": None, "department": None, "subdomain": None, "confidence": 0.0}), None
        if "Draft to rewrite" in spoken:  # The product's own wording, unchanged.
            draft = re.search(r"Draft to rewrite[^\n]*\n(.*?)\nWrite the user-facing reply now", spoken, re.S)
            return (draft.group(1) if draft else None), None
        return None, None
    spoken = re.sub(r"^Task:\s*", "", spoken).split("\n", 1)[0].strip()
    answered = bool(messages) and messages[-1].get("role") == "tool"
    low = spoken.lower()
    if about_notes := re.search(r"our notes say about (\w+)", low):  # It repeats what the request carries about that, and knows nothing else.
        carried = [s for m in messages for s in re.findall(r"[A-Z][\w ]+", text_of(m)) if s.lower().startswith(about_notes[1]) and len(s.split()) > 3]
        return ("The notes say: " + "; ".join(dict.fromkeys(s.strip() for s in carried)) + "." if carried else "I found nothing about that."), None
    if "ALREADY TOLD THEM" in json.dumps(messages):  # The Goal's record answered the first part. This is the rest.
        return "I looked in your documents too, and they don't change that.", None
    if answered and "Full schema is now loaded for this tool" in text_of(messages[-1]):  # The live path asks for the same call again.
        again = next(m["tool_calls"][0]["function"] for m in reversed(messages) if m.get("tool_calls"))
        return None, {"name": again["name"], "arguments": json.loads(again["arguments"])}
    if answered:
        # The tool's reply arrives wrapped as untrusted data; the Goal list inside it is JSON.
        goals = {m[0] for m in re.findall(r'"objectiveId": "([0-9a-f-]{36})", "statement": "([^"]+)"',
                                          text_of(messages[-1])) if m[1].lower() in low}
        listed = '"objectives":' in text_of(messages[-1])
        if "assistant_objective_progress" in tools and listed and len(goals) == 1:
            return None, {"name": "assistant_objective_progress", "arguments": {"objectiveId": goals.pop()}}
        # It adds nothing of its own: it repeats the refusal, why the run stopped, or its approval status.
        result = text_of(messages[-1])
        refused = re.search(r'"error": ("(?:[^"\\]|\\.)+")', result)
        if refused:
            return json.loads(refused[1]), None
        stopped = re.search(r'"stopReason": \{[^}]*"message": ("(?:[^"\\]|\\.)+")', result)
        if stopped:
            return "Here is what I found. " + json.loads(stopped[1]), None
        ended = re.search(r'"runs": \[\{[^}]*"status": "(\w+)"', result)
        if ended:
            return f"Here is what I found. The latest run's status is {ended[1]}.", None
        measured = re.search(r'"current": ([\d.]+)', result)
        if measured and '"currentStatus": "verified"' in result:
            target = re.search(r'"target": ([\d.]+)', result)
            return f"Here is what I found. Verified so far: {measured[1]} against a target of {target and target[1]}.", None
        latest = re.search(r'"latestRun": \{[^}]*"approvalStatus": "(\w+)"', result)
        if latest:
            return f"Here is what I found. The latest run's approval status is {latest[1]}.", None
        return "Here is what I found.", None
    # Said with an ID, the ID is passed on exactly as the person gave it.
    named = re.search(r"\bgoal ([0-9a-f]{8}-[0-9a-f-]{27})\b", low)
    if named and low.startswith("look up") and "assistant_objective_progress" in tools:
        return None, {"name": "assistant_objective_progress", "arguments": {"objectiveId": named[1]}}
    if named and low.startswith("start") and "assistant_start_goal" in tools:
        return None, {"name": "assistant_start_goal", "arguments": {"query": spoken, "objectiveId": named[1]}}
    if re.match(r"((no|actually|um|so|wait),? )*start my goal", low) and "assistant_start_goal" in tools:
        return None, {"name": "assistant_start_goal", "arguments": {"query": spoken}}
    # A name on its own answers the question asked just before, and only if the request carries that question.
    before = text_of(next((m for m in reversed(messages) if m.get("role") == "assistant"), {}))
    if "which Goal to start" in before and "start" not in low and "assistant_start_goal" in tools:
        return None, {"name": "assistant_start_goal", "arguments": {"query": spoken}}
    if low.startswith("how did my workflow") and "assistant_workflow_runs" in tools:
        return None, {"name": "assistant_workflow_runs", "arguments": {"limit": 1}}
    if "how is my goal" in low and "assistant_objective_progress" in tools:
        return None, {"name": "assistant_objective_progress", "arguments": {}}
    if low == "what is waiting for me?":
        return "One request is waiting for an approver.", None
    if low == "why?":  # It can only mean something if the request carries what Voice said first.
        told = "Request sent for approval" in json.dumps([m for m in messages if m.get("role") != "system"])
        return ("Because a change isn't made until someone approves it." if told else "I don't know what you mean."), None
    if re.fullmatch(r"yes[.!,]?", low):  # The product answers a yes to a question it asked. This one follows none.
        return "Nothing is waiting for a yes. What would you like to do?", None
    if low.startswith("mark the ticket resolved for the rules check"):
        return (None, {"name": "freshservice_tickets_update_status", "arguments": {"ticket_id": 4242, "status": 4}}) if "freshservice_tickets_update_status" in tools else ("I can't change tickets.", None)
    # The Play's own analysis step: it proposes nothing extra. The live path leaves the app's tools out when the app is down.
    if "freshservice_tickets_get" in tools or low.startswith("investigate why the ticket is stalled"):
        return "The ticket is close to its deadline.", None
    if " goal " in f"{low} " and not any(t.startswith("assistant_objective") for t in tools):
        return "I can't look up a Goal from here.", None
    return None, None


def matches(had: dict, groups: list) -> bool:
    """HubSpot's search: any of the groups, all of a group's filters. Only where a deal came from, when it was made and a company's address are looked at."""
    when = lambda v: int(v) if str(v).isdigit() else int(datetime.fromisoformat(str(v)).timestamp() * 1000)  # noqa: E731

    def one(f: dict) -> bool:
        name, value = f["propertyName"], had.get(f["propertyName"])
        if (name == "domain" or name.startswith("hs_analytics_source")) and f["operator"] == "EQ":
            return str(value).lower() == str(f["value"]).lower()
        if name == "createdate" and f["operator"] in ("GTE", "LT") and value:
            return (when(value) >= when(f["value"])) is (f["operator"] == "GTE")
        return True

    return not groups or any(all(one(f) for f in g["filters"]) for g in groups)


class Model(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def reply(self, status: int, body, kind: str = "application/json") -> None:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        if url.path == "/_m2/utterance":
            words = SAY[parse_qs(url.query)["conversation"][0]]
            return self.reply(200, {"text": words.pop(0)}) if words else self.reply(404, {})
        if url.path == "/_m2/state":
            return self.reply(200, {"held": HOLD["engaged"].is_set(), "reading": HOLD["reading"].is_set(), "writes": len(STATE.writes), "applied_at": TIMES,
                                    "asked": ASKED, "fault": {"mode": FAULT["mode"], "seen": FAULT["seen"]},
                                    "model": MODEL, "apps": APPS, "pace": PACE})
        if url.path == "/_m2/business":
            return self.reply(200, BUSINESS)
        if url.path == "/google_ads/_state":
            return self.reply(200, ADS)
        if url.path == "/salesforce/services/data/v59.0/query":
            return self.business("salesforce", {"done": True, "totalSize": len(BUSINESS["salesforce"]), "records": BUSINESS["salesforce"]})
        if url.path == "/zendesk/api/v2/tickets.json":
            return self.business("zendesk", {"tickets": BUSINESS["zendesk"], "next_page": None, **({"users": BUSINESS["people"]} if "include=users" in url.query else {})})
        if url.path in ("/stripe/v1/subscriptions", "/stripe/v1/invoices"):
            what, whose = url.path.rsplit("/", 1)[1], parse_qs(url.query).get("customer")
            mine = [x for x in BUSINESS["stripe"][what] if not whose or (x["customer"]["id"] if isinstance(x["customer"], dict) else x["customer"]) == whose[0]]
            return self.business("stripe", {"object": "list", "url": f"/v1/{what}", "has_more": False, "data": mine})
        if one := re.fullmatch(r"/stripe/v1/subscriptions/(\w+)", url.path):
            plan = next((s for s in BUSINESS["stripe"]["subscriptions"] if s["id"] == one[1]), None)
            return self.business("stripe", {**plan, "customer": plan["customer"]["id"]} if plan else {})
        if one := re.fullmatch(r"/hubspot/crm/v3/objects/(companies|tasks)/(\w+)", url.path):
            found = next((x for x in CRM[one[1]] if x["id"] == one[2]), None)
            return self.reply(200, found) if found else self.reply(404, {"category": "OBJECT_NOT_FOUND"})
        if url.path == "/hubspot/_state":
            return self.reply(200, CRM)
        if url.path == "/hubspot/crm/v3/properties/deals":
            return self.reply(200, {"results": CRM["fields"]})
        if url.path == "/hubspot/crm/v3/objects/deals/77":  # As the real one does, it returns only the fields asked for.
            asked = parse_qs(url.query).get("properties", [""])[0].split(",")
            return self.reply(200, {"id": "77", "properties": {name: CRM["deal"].get(name) for name in asked if name in {f["name"] for f in CRM["fields"]}}})
        if other := re.fullmatch(r"/hubspot/crm/v3/objects/deals/(8\d)", url.path):
            deal = CRM["deals"].get(other[1])
            return self.reply(200, {"id": other[1], "properties": deal}) if deal else self.reply(404, {"category": "OBJECT_NOT_FOUND"})
        if url.path == "/salesforce/_state":
            return self.reply(200, SALES)
        if url.path == f"{SOBJECT}/describe":
            return self.reply(200, {"name": "Opportunity", "fields": SALES["fields"]})
        if url.path == f"{SOBJECT}/{DEAL}":  # Every field the connection may see, the empty ones as null.
            return self.reply(200, SALES["record"])
        if url.path.startswith("/confluence/c1/wiki/"):
            at, trashed = url.path.removeprefix("/confluence/c1/wiki/"), parse_qs(url.query).get("status") == ["trashed"]
            page = lambda n: {"id": n, "title": WIKI["pages"][n][0], "status": "current", **dict(zip(("parentType", "parentId"), WIKI["pages"][n][2] or (None, None)))}  # noqa: E731
            if at == "api/v2/spaces/S1/pages":
                return self.reply(200, {"results": [] if trashed else [page(n) for n in WIKI["pages"]]})
            if at == "api/v2/spaces/S1/permissions":
                return self.reply(200, {"results": [{"principal": {"type": "user", "id": one}, "operation": {"key": "read", "targetType": "space"}} for one in WIKI["space"]]})
            if asked := re.fullmatch(r"rest/api/content/(\w+)/restriction/byOperation/read", at):
                found = [{"accountId": one} for one in WIKI["people"]] if asked[1] in WIKI["limited"] else []
                return self.reply(403, {}) if WIKI["down"] else self.reply(200, {"operation": "read", "restrictions": {"user": {"results": found}, "group": {"results": []}}})
            if at == "rest/api/user":  # An address, or none when they keep it to themselves.
                return self.reply(200, {"accountId": (one := parse_qs(url.query)["accountId"][0]), "email": WIKI["people"].get(one, "")})
            if at == "api/v2/folders/f1":
                return self.reply(200, {"id": "f1"})
            if (asked := re.fullmatch(r"api/v2/pages/(\w+)", at)) and asked[1] in WIKI["pages"]:
                return self.reply(200, {**page(asked[1]), "body": {"view": {"value": f"<p>{WIKI['pages'][asked[1]][1]}</p>"}}})
            return self.reply(404, {})
        if page := re.fullmatch(r"/notion/v1/pages/(\w+)", url.path):
            title = NOTION["pages"].get(page[1], [None])[0]
            return self.reply(200, self.notion(page[1])) if title else self.reply(404, {"object": "error", "code": "object_not_found"})
        if (page := re.fullmatch(r"/notion/v1/blocks/(\w+)/children", url.path)) and page[1] in NOTION["pages"]:
            words = {"rich_text": [{"plain_text": NOTION["pages"][page[1]][1]}]}
            return self.reply(200, {"object": "list", "has_more": False, "results": [{"id": f"b{page[1]}", "type": "paragraph", "has_children": False, "paragraph": words}]})
        if url.path == "/zendesk/api/v2/search.json":
            return self.reply(200, {"next_page": None, "results": [self.ticket(n) for n in TICKETS["solved"] if n not in TICKETS["gone"]]})
        if url.path == "/zendesk/api/v2/deleted_tickets.json":
            return self.reply(200, {"next_page": None, "deleted_tickets": [{"id": int(n), "deleted_at": at} for n, at in TICKETS["gone"].items()]})
        if (one := re.fullmatch(r"/zendesk/api/v2/tickets/(\d+)\.json", url.path)) and one[1] in TICKETS["solved"]:
            return self.reply(404, {"error": "RecordNotFound"}) if one[1] in TICKETS["gone"] else self.reply(200, {"ticket": self.ticket(one[1])})
        if kind := re.fullmatch(r"/hubspot/crm/v3/objects/(notes|emails)(?:/(\w+))?", url.path):
            # As the real one does: an archived record is only shown to who asks for archived ones, and a deleted one to nobody.
            if CRM["down"]:
                return self.reply(403, {"category": "MISSING_SCOPES"})
            archived = parse_qs(url.query).get("archived") == ["true"]
            shown = [n for n in CRM["notes"] if kind[1] == "notes" and bool(n.get("archived")) is archived]
            if not kind[2]:
                return self.reply(200, {"results": shown})
            one = next((n for n in shown if n["id"] == kind[2]), None)
            return self.reply(200, one) if one else self.reply(404, {"category": "OBJECT_NOT_FOUND"})
        return self.reply(404, {})

    def business(self, app: str, answer: dict) -> None:
        BUSINESS["asked"].append([app, self.command, self.path])
        time.sleep(BUSINESS["slow"])
        return self.reply(503, {}) if app in BUSINESS["down"] else self.reply(200, answer)

    def google_ads(self, body: dict) -> None:
        if self.path.endswith("/campaignBudgets:mutate"):  # All of it or none, as Google does.
            ADS["moved"].append(body["operations"])
            for one in body["operations"]:
                ADS["campaigns"][one["update"]["resourceName"].rsplit("/", 1)[1]]["budget"] = int(one["update"]["amountMicros"])
            return self.reply(200, {"results": [{"resourceName": one["update"]["resourceName"]} for one in body["operations"]]})
        if asked := re.search(r"campaign\.id = (\d+)$", body["query"]):
            one = ADS["campaigns"].get(asked[1])
            return self.reply(200, {"results": one and [{"campaign": {"id": asked[1], "name": one["name"], "status": "ENABLED"}, "campaignBudget": {
                "resourceName": f"customers/1234567890/campaignBudgets/{asked[1]}", "amountMicros": str(one["budget"]), "explicitlyShared": False}}] or []})
        first, last = re.search(r"BETWEEN '([\d-]+)' AND '([\d-]+)'", body["query"]).groups()
        return self.reply(200, {"results": [
            {"campaign": {"id": n, "name": ADS["campaigns"][n]["name"]}, "segments": {"date": day}, "customer": {"currencyCode": "USD"},
             "metrics": {"costMicros": str(cost * 1_000_000), "clicks": str(clicks), "conversions": conversions}}
            for day, n, cost, clicks, conversions in sorted(ADS["days"], reverse=True) if first <= day <= last]})

    def do_PATCH(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if other := re.fullmatch(r"/hubspot/crm/v3/objects/deals/(8\d)", urlparse(self.path).path):
            CRM["sent_each"].append([other[1], body["properties"]])
            if other[1] not in CRM["deals"]:
                return self.reply(404, {"category": "OBJECT_NOT_FOUND", "message": "WORDS-OF-THE-APP"})
            CRM["deals"][other[1]].update(body["properties"])
            return self.reply(200, {"id": other[1], "properties": CRM["deals"][other[1]]})
        if urlparse(self.path).path == f"{SOBJECT}/{DEAL}":
            SALES["sent"].append(body)
            if not set(body) <= {f["name"] for f in SALES["fields"] if f["updateable"]}:
                return self.reply(400, [{"errorCode": "INVALID_FIELD_FOR_INSERT_UPDATE"}])
            SALES["record"].update(body)
            return self.reply(204, b"")
        if urlparse(self.path).path != "/hubspot/crm/v3/objects/deals/77":
            return self.reply(404, {})
        CRM["sent"].append(body)
        if not set(body["properties"]) <= {f["name"] for f in CRM["fields"]}:
            return self.reply(400, {"category": "VALIDATION_ERROR"})
        CRM["deal"].update(body["properties"])
        return self.reply(200, {"id": "77", "properties": body["properties"]})

    def notion(self, page: str) -> dict:
        return {"object": "page", "id": page, "archived": False, "in_trash": page in NOTION["gone"], "last_edited_time": SINCE,
                "properties": {"Name": {"type": "title", "title": [{"plain_text": NOTION["pages"][page][0]}]}}}

    def ticket(self, n: str) -> dict:
        subject, said = TICKETS["solved"][n]
        return {"result_type": "ticket", "id": int(n), "subject": subject, "description": said, "status": "solved", "priority": "normal", "updated_at": SINCE}

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/google_ads/_state":
            ADS.update(body)
            return self.reply(200, {})
        if self.path.startswith("/google_ads/"):
            return self.google_ads(body)
        if self.path == "/hubspot/_deals":  # Deals 81 to 89, for the steps that go through a list.
            CRM["deals"].update(body)
            return self.reply(200, {})
        if self.path == "/web/search":  # The web has one page, about juniper.
            found = [{"title": "Juniper prices", "url": "https://juniper.example.com/prices", "content": "Juniper oil is sold by the litre this year."}]
            return self.reply(200, {"results": found if "juniper" in str(body.get("query")).lower() else []})
        if self.path == "/hubspot/_companies":
            CRM.update(companies=body["companies"], tasks=[])
            return self.reply(200, {})
        if self.path == "/hubspot/crm/v3/objects/companies/search":
            found = [c for c in CRM["companies"] if matches(c["properties"], body.get("filterGroups") or [])]
            return self.reply(200, {"total": len(found), "results": found[:int(body.get("limit") or 100)]})
        if self.path == "/hubspot/crm/v3/objects/tasks":
            CRM["tasks"].append({"id": f"{900 + len(CRM['tasks'])}", "properties": body["properties"], "associations": {"companies": {"results": [{"id": a["to"]["id"], "type": "task_to_company"} for a in body["associations"]]}}})
            return self.reply(201, CRM["tasks"][-1])
        if self.path == "/hubspot/_field":  # An admin of the account adds a field.
            CRM["fields"].append(body)
            return self.reply(200, {})
        if self.path == "/salesforce/_field":  # An admin of the account changes what this connection may set.
            next(f for f in SALES["fields"] if f["name"] == body["name"]).update(body)
            return self.reply(200, {})
        if self.path == "/hubspot/_note":  # Someone writes a note, or changes one.
            CRM["notes"] = [n for n in CRM["notes"] if n["id"] != body["id"]] + [body]
            return self.reply(200, {})
        if at := re.fullmatch(r"/notion/v1/databases/(\w+)/query", self.path):
            return self.reply(200, {"object": "list", "has_more": False, "next_cursor": None, "results": [self.notion(p) for p in NOTION["lists"].get(at[1], []) if p not in NOTION["gone"]]})
        if self.path == "/_m2/gone":  # Someone puts a page in Notion's trash, and deletes a ticket.
            NOTION["gone"] = body["notion"]
            TICKETS["gone"] = {n: datetime.now(timezone.utc).isoformat() for n in body["zendesk"]}
            return self.reply(200, {})
        if self.path.startswith("/confluence/c1/") and self.path.endswith("/permission/check"):
            return self.reply(200, {"hasPermission": body["subject"]["identifier"] in WIKI["people"]})
        if self.path == "/confluence/_limit":  # Someone changes who may view what.
            WIKI.update(body)
            return self.reply(200, {})
        if self.path == "/hubspot/_remove":  # Someone archives a note, puts it back, or deletes it for good; or the account refuses these reads.
            CRM["down"] = bool(body.get("down"))
            CRM["notes"] = [{**n, "archived": n["id"] in body["archived"]} for n in CRM["notes"] if n["id"] not in body["deleted"]]
            return self.reply(200, {})
        if self.path == "/odoo/jsonrpc":
            asked = body["params"]
            if asked["method"] == "authenticate":
                return self.reply(200, {"result": 7})
            model, verb, given, more = asked["args"][3:7]
            BUSINESS["asked"].append(["odoo", verb, model])
            if verb in ("write", "read") and "odoo" not in BUSINESS["down"]:
                rows = [r for r in BUSINESS["odoo"][model] if r["id"] in given[0]]
                if verb == "read":
                    return self.reply(200, {"result": [{k: r[k] for k in ("id", *more["fields"])} for r in rows]})
                for r in rows:
                    r.update(given[1])
                BUSINESS.setdefault("written", []).append([model, *given])
                return self.reply(503, {}) if BUSINESS.pop("lost", False) else self.reply(200, {"result": True})  # Changed, and its answer never arrives.
            (domain,) = given
            fits = {"in": lambda a, b: a in b, "=": lambda a, b: a == b, ">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b}
            value = lambda row, key: row[key][0] if isinstance(row[key], list) and key != "picking_ids" else row[key]  # noqa: E731
            rows = [r for r in BUSINESS["odoo"][model] if all(fits[op](value(r, key), wanted) for key, op, wanted in domain)][more.get("offset", 0):][:more.get("limit") or None]
            return self.reply(200, {"result": [{k: r[k] for k in ("id", *more["fields"])} for r in rows]}) if verb == "search_read" and "odoo" not in BUSINESS["down"] else self.reply(503, {})
        if self.path == "/_m2/business":
            BUSINESS.update(body, asked=[])
            return self.reply(200, {})
        if self.path == "/hubspot/crm/v3/objects/deals/search" and (BUSINESS["hubspot"] or BUSINESS["down"]):
            found = [d for d in BUSINESS["hubspot"] if matches(d["properties"], body.get("filterGroups") or [])]
            return self.business("hubspot", {"total": len(found), "results": found[:int(body.get("limit") or 100)]})
        if re.fullmatch(r"/hubspot/crm/v3/objects/\w+/search", self.path):
            found = [n for n in CRM["notes"] if not n.get("archived")] if "/notes/" in self.path else []
            return self.reply(200, {"total": len(found), "results": found})
        if self.path == "/_m2/say":
            SAY[body["conversation"]].append(body["text"])
            return self.reply(200, {})
        if self.path == "/_m2/pace":
            PACE.update(body)
            return self.reply(200, {})
        if self.path == "/_m2/hold":
            HOLD["armed"] = bool(body["armed"])
            if HOLD["armed"]:
                HOLD["slow"] = body.get("slow")
                HOLD["engaged"].clear()  # So the next hold is known by its own write, not by an earlier one's.
            HOLD["reads"] = bool(body.get("reads"))  # Asking the app whether the change is there takes as long as the test needs.
            HOLD["reading"].clear()
            (HOLD["read_on"].clear if HOLD["reads"] else HOLD["read_on"].set)()
            (HOLD["release"].clear if HOLD["armed"] else HOLD["release"].set)()  # Last: what follows the write must find the rest set.
            return self.reply(200, {})
        if self.path == "/_m2/fault":
            FAULT["release"].set()  # Anything still waiting on the previous fault is let go, unanswered.
            FAULT.update(mode=body["mode"], seen=[], release=threading.Event())
            return self.reply(200, {})
        if self.path.endswith("/moderations"):
            return self.reply(200, {"id": "m2", "model": "stand-in", "results": [
                {"flagged": False, "categories": {}, "category_scores": {}}]})
        if self.path.endswith("/embeddings") and FAULT["mode"] == "no_embeddings":  # Search by meaning is down. See VOYAGE_EMBEDDING_ENABLED in journey.py.
            FAULT["seen"].append({"at": time.time(), "method": "POST", "path": "embeddings"})
            return self.reply(503, {"error": {"message": "embeddings are down"}})
        if self.path.endswith("/embeddings") and PACE.get("embed"):  # Only where time is measured: a refusal makes the product retry.
            began, texts = time.time(), body["input"] if isinstance(body["input"], list) else [body["input"]]
            time.sleep(PACE["embed"])
            data = []
            for n, given in enumerate(texts):
                vector = embedded(str(given), int(body.get("dimensions") or 1536))
                data.append({"object": "embedding", "index": n, "embedding": base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode()
                             if body.get("encoding_format") == "base64" else vector})
            MODEL.append({"at": began, "until": time.time(), "about": "embedding"})
            return self.reply(200, {"object": "list", "model": body.get("model"), "data": data, "usage": {"prompt_tokens": 1, "total_tokens": 1}})
        if not self.path.endswith("/chat/completions"):
            MODEL.append({"at": time.time(), "until": time.time(), "refused": self.path})
            return self.reply(503, {"error": {"message": "no such model in this fixture"}})
        if not re.match(r"(gpt-|claude-|o\d|gemini-)", str(body.get("model") or "")):  # As the provider answers a name it doesn't have.
            MODEL.append({"at": time.time(), "until": time.time(), "refused": f"model {body.get('model')}"})
            return self.reply(404, {"error": {"message": "The model does not exist", "type": "invalid_request_error", "code": "model_not_found"}})
        if FAULT["mode"] == "no_analysis" and any(t.get("function", {}).get("name") == "freshservice_tickets_get" for t in body.get("tools") or []):
            FAULT["seen"].append({"at": time.time(), "method": "POST", "path": "model"})
            return self.reply(503, {"error": {"message": "the model is down"}})
        began = time.time()
        text, call = decide(body)
        MODEL.append(entry := {"at": began, "about": about(body.get("messages") or [{}]), "tools": len(body.get("tools") or []), "call": call and call["name"], "text": bool(text),
                      "format": bool(body.get("response_format")), "stream": bool(body.get("stream")),
                      "askers": sorted(set(re.findall(r"\(asked by the (\w+)\)", json.dumps(body.get("messages"))))),  # More than one when the request also carries an earlier question.
                      "ticket_tools": sorted({"freshservice_tickets_get", "freshservice_tickets_update_status"} & {t.get("function", {}).get("name") for t in body.get("tools") or []}),
                      "marks": sorted(set(re.findall(r"MARK-[A-Z]+", json.dumps(body.get("messages"))))),
                      "papers": sorted(set(re.findall(r"PAPER-(?:SHARED|KEPT|PRODUCTION|STAGING)", json.dumps(body.get("messages")))))})
        if text is None and call is None:
            MODEL[-1]["unanswered"] = {
                "system": text_of((body.get("messages") or [{}])[0])[-600:],
                "user": text_of((body.get("messages") or [{}])[-1])[-900:],
                "tools": sorted(t["function"]["name"] for t in body.get("tools") or [] if t.get("type") == "function")}
            return self.reply(503, {"error": {"message": "the stand-in has no rule for this request"}})
        delta: dict = {"role": "assistant", "content": text}
        if call:
            delta["tool_calls"] = [{"index": 0, "id": f"call_{len(MODEL)}", "type": "function", "function": {
                "name": call["name"], "arguments": json.dumps(call["arguments"])}}]
        done = "tool_calls" if call else "stop"
        base = {"id": "m2", "created": int(time.time()), "model": body.get("model") or "stand-in"}
        usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
        words = re.findall(r"\S+\s*", text or "")
        if not body.get("stream"):
            time.sleep(PACE["first"] + PACE["word"] * len(words))
            entry["until"] = time.time()
            return self.reply(200, {**base, "object": "chat.completion", "usage": usage, "choices": [
                {"index": 0, "finish_reason": done, "message": delta}]})
        chunks = [{"choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                  {"choices": [{"index": 0, "delta": {}, "finish_reason": done}]}, {"choices": [], "usage": usage}]
        line = lambda c: f"data: {json.dumps({**base, 'object': 'chat.completion.chunk', **c})}\n\n"  # noqa: E731
        if any(PACE.values()):
            if not call and words:
                chunks[:1] = [{"choices": [{"index": 0, "finish_reason": None, "delta": {"content": w, **({} if n else {"role": "assistant"})}}]}
                              for n, w in enumerate(words)]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for n, chunk in enumerate(chunks):
                time.sleep(PACE["word"] if n else PACE["first"])
                self.wfile.write(line(chunk).encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.close_connection = True
            entry["until"] = time.time()
            return None
        entry["until"] = time.time()
        raw = "".join(line(c) for c in chunks)
        return self.reply(200, (raw + "data: [DONE]\n\n").encode(), "text/event-stream")


ASKED: list[dict] = []  # Every request about a ticket, answered or not, whatever the fault. Never cleared.


def faults(handler) -> None:
    def kept(work):
        def one(self):
            if re.search(r"/tickets/\d+$", urlparse(self.path).path):
                ASKED.append({"at": time.time(), "method": self.command})
            return work(self)
        return one

    get, put = handler.do_GET, handler.do_PUT

    def seen(self) -> None:
        FAULT["seen"].append({"at": time.time(), "method": self.command, "path": urlparse(self.path).path})

    def down(self) -> None:
        seen(self)
        if self.command == "PUT":
            self._body()
        self._json(503, {"error": {"code": "service_unavailable"}})

    def do_get(self):
        if FAULT["mode"] == "down" and self.path.startswith(("/proxy/", "/connections/")):
            return down(self)
        if FAULT["mode"] == "revoked" and self.path.startswith(("/proxy/", "/connections/")):
            seen(self)
            return self._json(404, {"error": {"code": "unknown_connection"}})
        if FAULT["mode"] == "down_before_write" and self.path.endswith("/activities"):
            FAULT["mode"] = "down"
        if FAULT["seen"] and str(FAULT["mode"]).startswith("throttled") and re.search(r"/tickets/\d+$", urlparse(self.path).path):
            seen(self)  # The write was made; checking it is refused as too many requests, twice or every time.
            if FAULT["mode"] == "throttled_throughout" or len(FAULT["seen"]) <= 3:
                return self._json(429, {"message": "You have exceeded the limit of requests per minute"})
        if FAULT["mode"] == "written" and re.search(r"/tickets/\d+$", urlparse(self.path).path):
            FAULT["mode"] = "down"  # This read of the applied write is the last one served.
        if FAULT["seen"] and FAULT["mode"] in ("applied_then_silent", "silent") and re.search(r"/tickets/\d+$", urlparse(self.path).path):
            seen(self)  # A read of the ticket after the unanswered write.
        return get(self)

    def do_put(self):
        mode, release = FAULT["mode"], FAULT["release"]
        if mode == "down":
            return down(self)
        if mode == "down_after_write":
            FAULT["mode"] = "written"
        if mode and mode.startswith("throttled"):
            seen(self)
        if mode not in ("applied_then_silent", "silent"):
            return put(self)
        seen(self)
        if mode == "applied_then_silent":
            self._json = lambda *_answer: TIMES.append(time.time())  # Applied as usual; the answer is dropped.
            put(self)
        else:
            self._body()
        # The caller gives up by its own timeout. The fixture's lock isn't held, so it can still be read.
        release.wait(600)
        self.close_connection = True
        return None

    def paced(work):
        def one(self):
            if not self.path.startswith("/proxy/"):
                return work(self)
            entry = {"at": time.time(), "method": self.command, "path": urlparse(self.path).path}
            time.sleep(PACE["app"])
            try:
                return work(self)
            finally:
                APPS.append({**entry, "until": time.time()})
        return one

    handler.do_GET, handler.do_PUT = kept(paced(do_get)), kept(paced(do_put))


def main() -> None:
    global STATE
    config = json.loads(Path(sys.argv[1]).read_text())
    server, STATE = fixture.start(secret=config["secret"], signing_key=config["signing"], port=config["nango_port"],
                                  webhook_url=config["webhook"])
    answer = server.RequestHandlerClass._json

    def held(self, status, body):
        if self.command == "PUT" and status == 200 and "/proxy/api/v2/tickets/" in self.path:
            TIMES.append(time.time())
            ticket = STATE.ticket["ticket"]  # Freshservice stamps the time itself when a ticket is resolved or closed.
            ticket["stats"] = {**(ticket.get("stats") or {}), "resolved_at": ticket["updated_at"] if ticket["status"] in (4, 5) else None}
            if HOLD["armed"]:
                HOLD["engaged"].set()
                HOLD["release"].wait(600)
                if HOLD.get("slow"):  # Only slow: the answer comes after all.
                    return answer(self, status, body)
                self.close_connection = True
                return None
        if self.command == "GET" and HOLD.get("reads") and "/proxy/api/v2/tickets/" in self.path:
            HOLD["reading"].set()
            HOLD["read_on"].wait(600)
        return answer(self, status, body)

    server.RequestHandlerClass._json = held
    faults(server.RequestHandlerClass)
    ThreadingHTTPServer(("127.0.0.1", config["model_port"]), Model).serve_forever()


if __name__ == "__main__":
    main()
