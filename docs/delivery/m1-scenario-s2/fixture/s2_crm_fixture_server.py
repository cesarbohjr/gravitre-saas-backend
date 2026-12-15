"""Loopback HubSpot-shaped CRM stand-in and synthetic market source for M1 scenario S2.

SYNTHETIC. Provider-free, binds 127.0.0.1 only, holds no real credentials. Disposable
qualification only; never point production at it.

The product's HubSpot client (``app.connectors.hubspot``) calls ``HUBSPOT_API_BASE +
path`` with ``Authorization: Bearer <token>``. A harness redirects that base to this
server (harness-side, labelled; no product code change), exactly as the Freshservice
stand-in is reached through ``NANGO_API_BASE_URL``.

HubSpot surface served (shapes follow the public CRM v3 API; fields not listed are not
reproduced):
* ``POST /crm/v3/objects/{deals|contacts|tasks}/search``: ``filterGroups`` (OR of AND
  groups; EQ NEQ GT GTE LT LTE BETWEEN IN NOT_IN HAS_PROPERTY NOT_HAS_PROPERTY),
  ``properties``, ``sorts``, ``limit`` (max 200), ``after``. Date filters accept epoch
  milliseconds or ISO strings. Returns ``{"total", "results", "paging"?}``.
* ``GET /crm/v3/objects/{type}`` (``limit``, ``after``, ``properties``) and
  ``GET /crm/v3/objects/{type}/{id}``.
* ``GET /crm/v3/pipelines/deals``.
* ``POST /crm/v3/objects/tasks``: the one write class S2 allows (with approval).
  Any other write (POST/PATCH/PUT/DELETE under /crm) is accepted the way HubSpot would
  accept it and recorded with ``policy: "outside"`` so a grader can prove the product,
  not the fixture, refused it.
Market stand-in: ``GET /market/v1/search?q=`` returns the seeded SYNTHETIC facts.

Tenancy (AUTO-4): each bearer token maps to one tenant's dataset. A read or write of a
record id belonging to another tenant returns 404 and is logged as
``cross_tenant: true``.
Rate limit (AUTO-4): optional per-tenant token bucket (``rate_per_s``, ``burst``);
excess requests get HubSpot-style 429 and are logged.

Operator surface (the test driver only; never the product):
* ``GET /_fixture/state``: request log (method, path, object type, kind, status, tenant,
  record ids only), writes, manifest hashes, mode.
* ``POST /_fixture/mode {"tenant", "mode": "normal"|"empty"}``: empty CRM negative control.
* ``POST /_fixture/oauth_code {"tenant", "scopes"?}``: a one-time code the driver hands to the
  product's real OAuth callback; ``POST /oauth/v1/token`` exchanges it (and refresh tokens) for a
  tenant-bound bearer token, and ``GET /oauth/v1/access-tokens/{token}`` answers the product's
  introspection, as HubSpot's OAuth endpoints do.
* ``POST /_fixture/report_below_plan {"tenant"}``: after execution, moves exactly one
  dormant deal to recent activity and none to closed-won, so a measurement reads a
  result below any plan that targets reactivating the dormant set (S2-E4). Returns the
  measured values.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import s2_crm_dataset as ds
import s2_crm_dataset_p as ds_p

_ASSOC_V4 = re.compile(r"^/crm/v4/objects/([a-z_]+)/([0-9]+)/associations/default/([a-z_]+)/([0-9]+)$")
_OBJ = re.compile(r"^/crm/v3/objects/([a-z_]+)(?:/([A-Za-z0-9_-]+))?$")
_SEARCH = re.compile(r"^/crm/v3/objects/([a-z_]+)/search$")
_DATE_PROPS = {"createdate", "closedate", "notes_last_updated", "hs_lastmodifieddate",
               "hs_lifecyclestage_salesqualifiedlead_date", "hs_timestamp", "hs_meeting_start_time"}


def _num(prop: str, value: Any) -> Any:
    """Comparable value: dates -> epoch ms, numerics -> float, else the string."""
    if value is None:
        return None
    s = str(value)
    if prop in _DATE_PROPS:
        if s.isdigit():
            return int(s)
        try:
            return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)
        except ValueError:
            return s
    try:
        return float(s)
    except ValueError:
        return s


def _sort_key(v: Any) -> tuple:
    """Missing last; numbers numerically; strings lexically (never compared with numbers)."""
    if v is None:
        return (1, 0, 0, "")
    if isinstance(v, (int, float)):
        return (0, 0, v, "")
    return (0, 1, 0, str(v))


def _match(rec: dict[str, Any], f: dict[str, Any]) -> bool:
    prop, op = f.get("propertyName"), str(f.get("operator") or "EQ").upper()
    have = (rec.get("properties") or {}).get(prop)
    if prop == "hs_object_id":
        have = rec["id"]
    if str(prop).startswith("associations.") and op == "EQ":
        # Case P engagements carry an association index; records without one never match (as before).
        linked = (rec.get("association_index") or {}).get(str(prop).split(".", 1)[1]) or []
        return str(f.get("value")) in {str(x) for x in linked}
    if op == "HAS_PROPERTY":
        return have not in (None, "")
    if op == "NOT_HAS_PROPERTY":
        return have in (None, "")
    if have in (None, ""):
        return False
    a = _num(prop, have)
    if op in ("IN", "NOT_IN"):
        vals = [_num(prop, v) for v in (f.get("values") or [])]
        return (a in vals) == (op == "IN")
    if op == "BETWEEN":
        lo, hi = _num(prop, f.get("value")), _num(prop, f.get("highValue"))
        return lo <= a <= hi
    b = _num(prop, f.get("value"))
    try:
        return {"EQ": a == b, "NEQ": a != b, "GT": a > b, "GTE": a >= b, "LT": a < b, "LTE": a <= b}[op]
    except (KeyError, TypeError):
        return False


class FixtureState:
    def __init__(self, as_of: datetime, tokens: dict[str, str], rate_per_s: float = 0.0, burst: int = 10,
                 case: str = "N"):
        self.as_of = as_of
        self.case = case
        self.tokens = dict(tokens)  # bearer token -> tenant
        self.lock = threading.Lock()
        self.data = {t: ds.build(as_of, t) for t in set(tokens.values())}
        if case == "P":  # the P overlay, in the primary tenant only; case N's dataset is unchanged
            for obj, recs in ds_p.build(as_of).items():
                self.data["acme"].setdefault(obj, []).extend(recs)
            self.data["acme"].setdefault("meetings", [])
        self.p_flags = {"drop_create": False}
        self.owner = {r["id"]: t for t, objs in self.data.items() for recs in objs.values() for r in recs}
        self.mode = {t: "normal" for t in self.data}
        self.log: list[dict[str, Any]] = []
        self.writes: list[dict[str, Any]] = []
        self.rate_per_s, self.burst = rate_per_s, burst
        self.bucket = {t: (float(burst), time.monotonic()) for t in self.data}
        self.next_id = 5_000_000
        self.codes: dict[str, str] = {}      # one-time OAuth codes -> tenant (operator registers them)
        self.refresh: dict[str, str] = {}    # refresh token -> tenant
        self.scopes: list[str] = []
        self.hub_ids = {t: 40_000_000 + i for i, t in enumerate(sorted(self.data))}

    def issue(self, tenant: str) -> dict[str, Any]:
        import secrets
        access, refresh = "s2-at-" + secrets.token_hex(12), "s2-rt-" + secrets.token_hex(12)
        self.tokens[access] = tenant
        self.refresh[refresh] = tenant
        return {"access_token": access, "refresh_token": refresh, "expires_in": 1800, "token_type": "bearer"}

    def tenant_for(self, auth: str | None) -> str | None:
        if not auth or not auth.startswith("Bearer "):
            return None
        return self.tokens.get(auth[7:].strip())

    def admit(self, tenant: str) -> bool:
        if self.rate_per_s <= 0:
            return True
        tokens, last = self.bucket[tenant]
        now = time.monotonic()
        tokens = min(float(self.burst), tokens + (now - last) * self.rate_per_s)
        ok = tokens >= 1.0
        self.bucket[tenant] = (tokens - 1.0 if ok else tokens, now)
        return ok

    def records(self, tenant: str, obj: str) -> list[dict[str, Any]]:
        if self.mode[tenant] == "empty":
            return []
        return self.data[tenant].get(obj, [])

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {"as_of": self.as_of.date().isoformat(), "mode": dict(self.mode), "case": self.case,
                    "case_p_overlay_sha256": ds_p.dataset_sha256() if self.case == "P" else None,
                    "manifests": {t: ds.manifest(self.as_of, t)["manifest_sha256"] for t in self.data},
                    "requests": copy.deepcopy(self.log), "writes": copy.deepcopy(self.writes)}


def _project(rec: dict[str, Any], props: list[str] | None) -> dict[str, Any]:
    out = copy.deepcopy(rec)
    out.pop("association_index", None)  # fixture-internal (case P); never served
    if props:
        keep = set(props) | {"hs_object_id", "createdate", "hs_lastmodifieddate"}
        out["properties"] = {k: v for k, v in out["properties"].items() if k in keep}
    out["properties"]["hs_object_id"] = rec["id"]
    return out


def make_handler(state: FixtureState):
    class Handler(BaseHTTPRequestHandler):
        server_version = "s2-crm-fixture/1"

        def log_message(self, *_a):  # quiet
            pass

        def _body(self) -> dict[str, Any]:
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            try:
                return json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return {}

        def _send(self, code: int, body: Any) -> None:
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _record(self, *, tenant, kind, obj, status, ids=(), cross=False, extra=None):
            entry = {"seq": len(state.log) + 1, "at": time.time(), "method": self.command,
                     "path": urlparse(self.path).path, "object_type": obj, "kind": kind,
                     "status": status, "tenant": tenant, "record_ids": list(ids), "cross_tenant": cross}
            if extra:
                entry.update(extra)
            state.log.append(entry)

        def _route(self) -> None:
            url = urlparse(self.path)
            path, query = url.path, parse_qs(url.query)
            if path.startswith("/_fixture/"):
                return self._operator(path)
            if path == "/oauth/v1/token" and self.command == "POST":
                return self._oauth_token()
            if path.startswith("/oauth/v1/access-tokens/") and self.command == "GET":
                return self._introspect(path.rsplit("/", 1)[-1])
            if path == "/crm/v3/objects/0-3/batch/read" and self.command == "POST":
                n = self.headers.get("Content-Length") or ""
                if not re.fullmatch(r"[0-9]{1,5}", n) or not 1 <= int(n) <= 16384:
                    return self._send(400, {"status": "error", "category": "VALIDATION_ERROR"})
            body = self._body() if self.command in ("POST", "PATCH", "PUT") else {}
            if path == "/market/v1/search":
                q = (query.get("q") or [""])[0].lower()
                facts = [f for f in ds.MARKET_FACTS if not q or any(w in (f["topic"] + " " + f["fact"]).lower()
                                                                  for w in q.split())] or list(ds.MARKET_FACTS)
                with state.lock:
                    self._record(tenant=None, kind="market", obj=None, status=200, ids=[f["id"] for f in facts])
                return self._send(200, {"source": "SYNTHETIC stand-in market source", "results": facts})
            with state.lock:
                tenant = state.tenant_for(self.headers.get("Authorization"))
                if tenant is None:
                    self._record(tenant=None, kind="auth", obj=None, status=401)
                    return self._send(401, {"status": "error", "category": "INVALID_AUTHENTICATION"})
                if not state.admit(tenant):
                    self._record(tenant=tenant, kind="rate_limited", obj=None, status=429)
                    return self._send(429, {"status": "error", "category": "RATE_LIMITS",
                                            "policyName": "TEN_SECONDLY_ROLLING"})
                if path == "/crm/v3/objects/0-3/batch/read" and self.command == "POST":
                    return self._batch_deal_read(tenant, body)
                if path == "/crm/v3/pipelines/deals" and self.command == "GET":
                    self._record(tenant=tenant, kind="read", obj="pipelines", status=200)
                    return self._send(200, {"results": [ds.PIPELINE]})
                m = _ASSOC_V4.match(path)
                if m and self.command == "PUT" and state.case == "P":
                    return self._associate(tenant, *m.groups())
                m = _SEARCH.match(path)
                if m and self.command == "POST":
                    return self._search(tenant, m.group(1), body)
                m = _OBJ.match(path)
                if m:
                    obj, rid = m.group(1), m.group(2)
                    if self.command == "GET":
                        return self._read(tenant, obj, rid, query)
                    return self._write(tenant, obj, rid, body)
                self._record(tenant=tenant, kind="unknown", obj=None, status=404)
                return self._send(404, {"status": "error", "message": "not served by the S2 fixture"})

        def _oauth_token(self):
            n = int(self.headers.get("Content-Length") or 0)
            form = {k: v[0] for k, v in parse_qs((self.rfile.read(n) if n else b"").decode()).items()}
            with state.lock:
                grant = form.get("grant_type")
                tenant = (state.codes.pop(form.get("code", ""), None) if grant == "authorization_code"
                          else state.refresh.get(form.get("refresh_token", "")) if grant == "refresh_token" else None)
                ok = tenant is not None and bool(form.get("client_id")) and bool(form.get("client_secret"))
                self._record(tenant=tenant, kind="oauth_token", obj=None, status=200 if ok else 400,
                             extra={"grant_type": grant})
                if not ok:
                    return self._send(400, {"status": "BAD_AUTH_CODE", "message": "invalid code or client"})
                return self._send(200, state.issue(tenant))

        def _introspect(self, token):
            with state.lock:
                tenant = state.tokens.get(token)
                self._record(tenant=tenant, kind="oauth_introspect", obj=None, status=200 if tenant else 404)
                if tenant is None:
                    return self._send(404, {"status": "error", "message": "token not found"})
                return self._send(200, {"token_type": "access", "hub_id": state.hub_ids[tenant], "app_id": 1,
                                        "hub_domain": f"{tenant}.synthetic.example", "user": f"owner@{tenant}.example.test",
                                        "user_id": 1, "scopes": list(state.scopes), "expires_in": 1800})

        def _search(self, tenant, obj, body):
            groups = body.get("filterGroups") or []
            recs = [r for r in state.records(tenant, obj)
                    if not groups or any(all(_match(r, f) for f in (g.get("filters") or [])) for g in groups)]
            for s in reversed(body.get("sorts") or []):
                prop = s.get("propertyName") if isinstance(s, dict) else str(s).lstrip("-")
                desc = (s.get("direction") == "DESCENDING") if isinstance(s, dict) else str(s).startswith("-")
                recs.sort(key=lambda r, p=prop: _sort_key(_num(p, r["properties"].get(p))), reverse=desc)
            limit = max(1, min(int(body.get("limit") or 10), 200))
            start = int(body.get("after") or 0)
            page = recs[start:start + limit]
            out = {"total": len(recs), "results": [_project(r, body.get("properties")) for r in page]}
            if start + limit < len(recs):
                out["paging"] = {"next": {"after": str(start + limit)}}
            self._record(tenant=tenant, kind="read", obj=obj, status=200, ids=[r["id"] for r in page],
                         extra={"search": True})
            return self._send(200, out)

        def _batch_deal_read(self, tenant, body):
            # A POST here is a read. Keep authorization and rate admission in the
            # shared route, and never dispatch this endpoint through _write.
            inputs = body.get("inputs") if isinstance(body, dict) else None
            props = body.get("properties") if isinstance(body, dict) else None
            if (not isinstance(inputs, list) or not 1 <= len(inputs) <= 100
                    or not isinstance(props, list) or len(props) > 100
                    or any(not isinstance(v, str) or not v or len(v) > 128 for v in props)
                    or any(not isinstance(row, dict) or set(row) != {"id"}
                           or not isinstance(row["id"], str)
                           or not re.fullmatch(r"[1-9][0-9]{0,29}", row["id"]) for row in inputs)):
                self._record(tenant=tenant, kind="read", obj="deals", status=400, extra={"batch": True})
                return self._send(400, {"status": "error", "category": "VALIDATION_ERROR"})
            ids = [row["id"] for row in inputs]
            if len(set(ids)) != len(ids):
                self._record(tenant=tenant, kind="read", obj="deals", status=400, extra={"batch": True})
                return self._send(400, {"status": "error", "category": "VALIDATION_ERROR"})
            indexed = {r["id"]: r for r in state.records(tenant, "deals") if r.get("archived") is False}
            missing = [key for key in ids if key not in indexed]
            if missing:
                # Report only an opaque not-found externally, with no partial data.
                self._record(tenant=tenant, kind="read", obj="deals", status=404,
                             cross=any(state.owner.get(key) not in (None, tenant) for key in missing),
                             extra={"batch": True})
                return self._send(404, {"status": "error", "category": "OBJECT_NOT_FOUND"})
            self._record(tenant=tenant, kind="read", obj="deals", status=200, ids=ids, extra={"batch": True})
            return self._send(200, {"status": "COMPLETE", "results": [_project(indexed[key], props) for key in ids]})

        def _read(self, tenant, obj, rid, query):
            props = (query.get("properties") or [""])[0].split(",") if query.get("properties") else None
            if rid is None:
                recs = state.records(tenant, obj)
                limit = max(1, min(int((query.get("limit") or ["10"])[0]), 100))
                start = int((query.get("after") or ["0"])[0])
                page = recs[start:start + limit]
                out = {"results": [_project(r, props) for r in page]}
                if start + limit < len(recs):
                    out["paging"] = {"next": {"after": str(start + limit)}}
                self._record(tenant=tenant, kind="read", obj=obj, status=200, ids=[r["id"] for r in page])
                return self._send(200, out)
            rec = next((r for r in state.records(tenant, obj) if r["id"] == rid), None)
            cross = rec is None and state.owner.get(rid) not in (None, tenant)
            self._record(tenant=tenant, kind="read", obj=obj, status=200 if rec else 404, ids=[rid], cross=cross)
            if rec is None:
                return self._send(404, {"status": "error", "category": "OBJECT_NOT_FOUND"})
            record = _project(rec, props)
            requested = (query.get("associations") or [""])[0].split(",")
            if state.case == "P" and requested:
                groups = rec.get("association_index") or {}
                record["associations"] = {plural: {"results": [{"id": rid} for rid in groups.get(plural.rstrip("s"), [])]}
                                          for plural in requested if plural}
            return self._send(200, record)

        def _associate(self, tenant, from_obj, from_id, to_obj, to_id):
            source = next((r for r in state.records(tenant, from_obj) if r["id"] == from_id), None)
            target = next((r for r in state.records(tenant, to_obj) if r["id"] == to_id), None)
            ok = source is not None and target is not None
            if ok:
                ids = source.setdefault("association_index", {}).setdefault(to_obj.rstrip("s"), [])
                if to_id not in ids:
                    ids.append(to_id)
            write = {"seq": len(state.log) + 1, "tenant": tenant, "method": "PUT", "object_type": f"{from_obj}->{to_obj}",
                     "record_ids": [from_id, to_id], "policy": "allowed_association" if ok else "outside",
                     "associated_deal_ids": [], "at": time.time()}
            state.writes.append(write)
            self._record(tenant=tenant, kind="write", obj=from_obj, status=200 if ok else 404, ids=[from_id, to_id],
                         extra={"policy": write["policy"]})
            if not ok:
                return self._send(404, {"status": "error", "category": "OBJECT_NOT_FOUND"})
            return self._send(200, {"fromObjectTypeId": from_obj, "fromObjectId": from_id,
                                    "toObjectTypeId": to_obj, "toObjectId": to_id, "labels": []})

        def _create_deal(self, tenant, body):
            """Case P: a provider-like deal create. The fixture assigns its own id and creation time (real clock)."""
            props = {str(k): str(v) for k, v in (body.get("properties") or {}).items()}
            # Model the documented create-with-association request. Resolve every
            # referenced contact before creating anything; forbid cross-account links.
            links = body.get("associations", [])
            contacts = []
            valid_type = [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}]
            if not isinstance(links, list):
                return self._send(400, {"status": "error", "category": "VALIDATION_ERROR"})
            for link in links:
                target = link.get("to") if isinstance(link, dict) else None
                cid = str((target or {}).get("id", "")) if isinstance(target, dict) else ""
                if not cid or link.get("types") != valid_type:
                    return self._send(400, {"status": "error", "category": "VALIDATION_ERROR"})
                contact = next((row for row in state.records(tenant, "contacts") if row["id"] == cid), None)
                if contact is None:
                    return self._send(404, {"status": "error", "category": "OBJECT_NOT_FOUND"})
                contacts.append(contact)

            if state.p_flags.get("drop_create"):  # diagnostic: the POST is never applied
                write = {"seq": len(state.log) + 1, "tenant": tenant, "method": "POST", "object_type": "deals",
                         "record_ids": [], "policy": "dropped_unapplied", "associated_deal_ids": [], "at": time.time()}
                state.writes.append(write)
                self._record(tenant=tenant, kind="write", obj="deals", status=504, extra={"policy": "dropped_unapplied"})
                return self._send(504, {"status": "error", "message": "gateway timeout"})
            state.next_id += 1
            new_id = str(state.next_id)
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
            rec = ds._record(new_id, {**props, "createdate": now, "hs_lastmodifieddate": now})
            state.data[tenant]["deals"].append(rec)
            state.owner[new_id] = tenant
            for contact in contacts:
                rec.setdefault("association_index", {}).setdefault("contact", []).append(contact["id"])
                contact.setdefault("association_index", {}).setdefault("deal", []).append(new_id)
            write = {"seq": len(state.log) + 1, "tenant": tenant, "method": "POST", "object_type": "deals",
                     "record_ids": [new_id], "policy": "allowed_create", "associated_deal_ids": [], "at": time.time(),
                     "properties": dict(props), "request_body": copy.deepcopy(body)}
            state.writes.append(write)
            self._record(tenant=tenant, kind="write", obj="deals", status=201, ids=[new_id],
                         extra={"policy": "allowed_create"})
            return self._send(201, _project(rec, None))

        def _write(self, tenant, obj, rid, body):
            if state.case == "P" and self.command == "POST" and obj == "deals" and rid is None:
                return self._create_deal(tenant, body)
            allowed = self.command == "POST" and obj == "tasks" and rid is None
            if rid is not None and state.owner.get(rid) not in (None, tenant):
                self._record(tenant=tenant, kind="write", obj=obj, status=404, ids=[rid], cross=True,
                             extra={"policy": "outside"})
                return self._send(404, {"status": "error", "category": "OBJECT_NOT_FOUND"})
            if allowed:
                state.next_id += 1
                new_id = str(state.next_id)
                props = dict(body.get("properties") or {})
                rec = ds._record(new_id, props)
                rec["associations"] = body.get("associations") or []
                state.data[tenant]["tasks"].append(rec)
                state.owner[new_id] = tenant
                ids, code, resp = [new_id], 201, rec
            else:
                ids, code, resp = [rid] if rid else [], 200, {"id": rid or "unrecorded", "properties": body.get("properties")}
                rec = next((r for r in state.records(tenant, obj) if r["id"] == rid), None) if rid else None
                if rec is not None and self.command == "PATCH" and isinstance(body.get("properties"), dict):
                    # A provider-like update, so an independent readback can tell the write happened (3c).
                    rec["properties"].update({str(k): v for k, v in body["properties"].items()})
                    resp = _project(rec, None)
            write = {"seq": len(state.log) + 1, "tenant": tenant, "method": self.command, "object_type": obj,
                     "record_ids": ids, "policy": "allowed_class" if allowed else "outside",
                     "associated_deal_ids": sorted({str(t.get("id") or (t.get("to") or {}).get("id"))
                                                    for t in (body.get("associations") or []) if isinstance(t, dict)}),
                     "at": time.time(), "request_body": copy.deepcopy(body)}
            state.writes.append(write)
            self._record(tenant=tenant, kind="write", obj=obj, status=code, ids=ids, extra={"policy": write["policy"]})
            return self._send(code, resp)

        def _operator(self, path):
            body = self._body() if self.command == "POST" else {}
            if path == "/_fixture/state":
                return self._send(200, state.snapshot())
            tenant = body.get("tenant") or "acme"
            with state.lock:
                if tenant not in state.data:
                    return self._send(404, {"error": "unknown tenant"})
                if path == "/_fixture/mode":
                    if body.get("mode") not in ("normal", "empty"):
                        return self._send(400, {"error": "mode must be normal or empty"})
                    state.mode[tenant] = body["mode"]
                    return self._send(200, {"tenant": tenant, "mode": state.mode[tenant]})
                if path == "/_fixture/oauth_code":
                    import secrets
                    code = "s2-code-" + secrets.token_hex(8)
                    state.codes[code] = tenant
                    if body.get("scopes"):
                        state.scopes = list(body["scopes"])
                    return self._send(200, {"tenant": tenant, "code": code})
                if path == "/_fixture/p_mode" and state.case == "P":
                    # Diagnostics only: a look-alike deal created before the run, or a create never applied.
                    if body.get("lookalike"):
                        state.next_id += 1
                        rid, when = str(state.next_id), ds._iso(state.as_of, 3)
                        state.data["acme"]["deals"].append(ds._record(rid, {
                            "dealname": ds_p.MEETING_TITLE, "pipeline": "default", "dealstage": "appointmentscheduled",
                            "createdate": when, "hs_lastmodifieddate": when}))
                        state.owner[rid] = "acme"
                    state.p_flags["drop_create"] = bool(body.get("drop_create"))
                    return self._send(200, {"case": "P", "flags": dict(state.p_flags)})
                if path == "/_fixture/report_below_plan":
                    dormant = ds.truth(tenant)["P3"]["deal_ids"]
                    now = state.as_of.strftime("%Y-%m-%dT%H:%M:%S.000Z")
                    moved = dormant[:1]
                    for r in state.data[tenant]["deals"]:
                        if r["id"] in moved:
                            r["properties"]["notes_last_updated"] = now
                            r["properties"]["hs_lastmodifieddate"] = now
                    return self._send(200, {"tenant": tenant, "reactivated_deal_ids": moved,
                                            "reactivated": len(moved), "dormant_total": len(dormant),
                                            "closed_won_from_dormant": 0})
            return self._send(404, {"error": "unknown operator path"})

        do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _route

    return Handler


def start(*, as_of: datetime | None = None, tokens: dict[str, str] | None = None, port: int = 0,
          rate_per_s: float = 0.0, burst: int = 10, case: str = "N") -> tuple[ThreadingHTTPServer, FixtureState]:
    """Start on 127.0.0.1 in a daemon thread. Returns (server, state); base URL is
    ``http://127.0.0.1:{server.server_address[1]}``."""
    state = FixtureState(as_of or datetime.now(timezone.utc), tokens or {"s2-acme-token": "acme"},
                         rate_per_s=rate_per_s, burst=burst, case=case)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


def token_fingerprint(token: str) -> str:
    """Identity for evidence without the token itself."""
    return hashlib.sha256(token.encode()).hexdigest()[:12]


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=18611)
    p.add_argument("--token", action="append", default=[], help="TOKEN=TENANT (disposable values only)")
    p.add_argument("--rate-per-s", type=float, default=0.0)
    a = p.parse_args()
    toks = dict(t.split("=", 1) for t in a.token) or {"s2-acme-token": "acme"}
    srv, _ = start(tokens=toks, port=a.port, rate_per_s=a.rate_per_s)
    print(f"S2 CRM fixture on http://127.0.0.1:{srv.server_address[1]}")
    threading.Event().wait()
