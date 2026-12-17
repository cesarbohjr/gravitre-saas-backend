"""The CRM capability's wire boundary must never resend a mutation.

A real httpx transport handler emulates a provider committing a request before
its reply is lost. This is a deterministic, provider-free fault test, not a
live-provider or durable recovery certification. Core owns reconciliation.
"""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

import httpx

from app.connectors import hubspot, salesforce


class DealTransportSingleDispatchTests(unittest.TestCase):
    def _writes(self):
        return (
            ("hubspot-create", hubspot.HubSpotAPIError, "POST", "/crm/v3/objects/deals",
             {"properties": {"dealname": "fixture"}}, lambda: hubspot.create_deal("fixture", {"dealname": "fixture"})),
            ("hubspot-update", hubspot.HubSpotAPIError, "PATCH", "/crm/v3/objects/deals/42",
             {"properties": {"dealstage": "qualified"}}, lambda: hubspot.update_deal("fixture", "42", {"dealstage": "qualified"})),
            ("hubspot-stage", hubspot.HubSpotAPIError, "PATCH", "/crm/v3/objects/deals/42",
             {"properties": {"dealstage": "qualified"}}, lambda: hubspot.update_deal_stage("fixture", "42", "qualified")),
            ("salesforce-create", salesforce.SalesforceAPIError, "POST", "/services/data/v59.0/sobjects/Opportunity",
             {"Name": "fixture"}, lambda: salesforce.create_opportunity("https://fixture.invalid", "fixture", {"Name": "fixture"})),
            ("salesforce-update", salesforce.SalesforceAPIError, "PATCH", "/services/data/v59.0/sobjects/Opportunity/42",
             {"StageName": "Qualified"}, lambda: salesforce.update_opportunity("https://fixture.invalid", "fixture", "42", {"StageName": "Qualified"})),
            ("salesforce-stage", salesforce.SalesforceAPIError, "PATCH", "/services/data/v59.0/sobjects/Opportunity/42",
             {"StageName": "Qualified"}, lambda: salesforce.update_opportunity_stage("https://fixture.invalid", "fixture", "42", "Qualified")),
        )

    def _observe(self, handler):
        # Keep the real HTTPX Request/Response path; no network, no provider key.
        client = httpx.Client
        transport = httpx.MockTransport(handler)
        return patch.object(httpx, "Client", side_effect=lambda **kw: client(transport=transport, **kw))

    def test_ambiguous_committed_response_never_resends(self):
        for name, error, method, path, body, send in self._writes():
            for fault in ("timeout", "disconnect", 500, 502, 503):
                with self.subTest(action=name, fault=fault):
                    effects = []

                    def handler(request):
                        self.assertEqual(request.method, method)
                        self.assertEqual(request.url.path, path)
                        self.assertEqual(json.loads(request.content), body)
                        effects.append(json.loads(request.content))
                        # First request already applied. A retry would appear
                        # successful but hide a duplicate provider effect.
                        if len(effects) == 1:
                            if fault == "timeout":
                                raise httpx.ReadTimeout("reply lost after commit", request=request)
                            if fault == "disconnect":
                                raise httpx.ReadError("reply disconnected after commit", request=request)
                            return httpx.Response(fault, json={"error": "ambiguous"})
                        return httpx.Response(200, json={"id": "42"})

                    with self._observe(handler), patch.object(hubspot.time, "sleep"):
                        with self.assertRaises(error) as caught:
                            send()
                    self.assertEqual(effects, [body])
                    self.assertEqual(caught.exception.status_code, fault if isinstance(fault, int) else None)

    def test_rate_limit_is_reported_without_mutation_resend(self):
        for name, error, method, path, body, send in self._writes():
            with self.subTest(action=name):
                requests = []

                def handler(request):
                    requests.append(request)
                    return httpx.Response(429, json={"error": "rate limited"})

                with self._observe(handler), patch.object(hubspot.time, "sleep"):
                    with self.assertRaises(error) as caught:
                        send()
                self.assertEqual(caught.exception.status_code, 429)
                self.assertEqual(len(requests), 1)

    def test_success_preserves_exact_provider_request(self):
        for name, error, method, path, body, send in self._writes():
            with self.subTest(action=name):
                observed = []

                def handler(request):
                    observed.append((request.method, request.url.path, json.loads(request.content)))
                    return httpx.Response(200, json={"id": "42"})

                with self._observe(handler):
                    self.assertEqual(send(), {"id": "42"})
                self.assertEqual(observed, [(method, path, body)])

    def test_pipedrive_existing_transport_never_resends(self):
        # Pipedrive already sends exactly once; retain that boundary for the
        # third binding in the same crm.deal.create/update capability.
        from app.connectors import pipedrive_api

        base = "https://fixture.invalid"
        for method, path, payload, send in (
            ("POST", "/api/v1/deals", {"title": "fixture"},
             lambda: pipedrive_api.create_deal("fixture", api_base=base, payload={"title": "fixture"})),
            ("PUT", "/api/v1/deals/42", {"stage_id": 2},
             lambda: pipedrive_api.update_deal("fixture", api_base=base, deal_id="42", payload={"stage_id": 2})),
        ):
            for fault in ("timeout", "disconnect", 429, 500, 502, 503, 200):
                with self.subTest(method=method, fault=fault):
                    requests = []

                    def handler(request):
                        requests.append((request.method, request.url.path, json.loads(request.content)))
                        if fault == "timeout":
                            raise httpx.ReadTimeout("reply lost after commit", request=request)
                        if fault == "disconnect":
                            raise httpx.ReadError("reply disconnected after commit", request=request)
                        return httpx.Response(fault, json={"id": "42"})

                    with self._observe(handler):
                        if fault == 200:
                            self.assertEqual(send(), {"id": "42"})
                        elif isinstance(fault, int):
                            with self.assertRaises(pipedrive_api.PipedriveAPIError) as caught:
                                send()
                            self.assertEqual(caught.exception.status_code, fault)
                        else:
                            with self.assertRaises(httpx.HTTPError):
                                send()
                    self.assertEqual(requests, [(method, path, payload)])

    def test_independent_read_retains_rate_limit_and_transient_retry(self):
        for name, read in (
            ("hubspot", lambda: hubspot.get_deal("fixture", "42")),
            ("salesforce", lambda: salesforce.get_opportunity("https://fixture.invalid", "fixture", "42")),
        ):
            with self.subTest(provider=name):
                observed = []

                def handler(request):
                    observed.append(request.method)
                    if len(observed) == 1:
                        return httpx.Response(429, json={"error": "rate limited"})
                    if len(observed) == 2:
                        return httpx.Response(503, json={"error": "transient"})
                    return httpx.Response(200, json={"id": "42"})

                with self._observe(handler), patch.object(hubspot.time, "sleep"):
                    self.assertEqual(read(), {"id": "42"})
                self.assertEqual(observed, ["GET", "GET", "GET"])


if __name__ == "__main__":
    unittest.main()
