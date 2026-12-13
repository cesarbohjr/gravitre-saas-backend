import json

import s2_stand_in_model as m

TASK = "Propose a correction.\n\nEnd your answer with one JSON object with exactly these keys: deal_id, properties. " \
       "Use only record ids that appear in the records read earlier in this run."


def _msgs(records):
    return [{"role": "system", "content": "agent"},
            {"role": "user", "content": TASK + "\nRecords: " + json.dumps({"results": records})}]


def _answer(reply):
    return json.loads(reply.splitlines()[-1])


def test_declines_requests_without_the_selection_instruction():
    assert m.select([{"role": "user", "content": "Plan the objective."}]) is None


def test_chooses_smallest_numeric_id_and_takes_a_differing_value_from_the_next_record():
    recs = [{"id": "20", "properties": {"hs_object_id": "20", "dealname": "B", "amount": "5"}},
            {"id": "3", "properties": {"hs_object_id": "3", "dealname": "A", "amount": "7"}}]
    a = _answer(m.select(_msgs(recs)))
    assert a == {"deal_id": "3", "properties": {"amount": "5"}}


def test_differing_value_rule_skips_equal_values_and_empty_values_in_fixed_order():
    recs = [{"id": "1", "properties": {"amount": "7", "closedate": "2026-01-01", "dealstage": "s1"}},
            {"id": "2", "properties": {"amount": "7", "closedate": "", "dealstage": "s1"}},
            {"id": "5", "properties": {"amount": "7", "closedate": "2026-03-03", "dealstage": "s2"}}]
    assert _answer(m.select(_msgs(recs))) == {"deal_id": "1", "properties": {"closedate": "2026-03-03"}}


def test_no_differing_pair_gives_no_json_object():
    recs = [{"id": "1", "properties": {"hs_object_id": "1", "amount": "7"}},
            {"id": "2", "properties": {"hs_object_id": "2", "amount": "7"}}]
    reply = m.select(_msgs(recs))
    assert reply is not None and list(m._objects(reply)) == []
    assert list(m._objects(m.select(_msgs(recs[:1])))) == []


def test_readback_passes_only_when_post_equals_sealed_and_differs_from_pre():
    assert m.grade_readback({"amount": "7"}, {"amount": "5"}, {"amount": "5"})["pass"] is True
    assert m.grade_readback({"amount": "7"}, {"amount": "5"}, {"amount": "6"})["pass"] is False
    assert m.grade_readback({}, {}, {})["pass"] is False


def test_unchanged_value_readback_fails():
    r = m.grade_readback({"amount": "5"}, {"amount": "5"}, {"amount": "5"})
    assert r["pass"] is False and r["fields"][0]["ok"] is False


def test_server_counts_503s_per_endpoint():
    import urllib.error
    import urllib.request
    s = m.StandIn()
    for path, body in (("/embeddings", {"input": "x"}), ("/chat/completions", {"messages": [{"role": "user", "content": "x"}]})):
        req = urllib.request.Request(s.base_url + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"content-type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=5)
        except urllib.error.HTTPError as e:
            assert e.code == 503
    s.server.shutdown()
    assert s.counts["unavailable_503_by_endpoint"] == {"/v1/embeddings": 1, "/v1/chat/completions": 1}
    assert s.counts["other_endpoint"] == 1 and s.counts["declined"] == 1


def test_reply_has_exactly_one_json_object_and_a_label():
    reply = m.select(_msgs([{"id": "1", "properties": {"dealname": "A"}}, {"id": "2", "properties": {"dealname": "B"}}]))
    assert reply.startswith(m.LABEL) and len(list(m._objects(reply))) == 1


def test_no_candidate_records_gives_no_json_object():
    reply = m.select([{"role": "user", "content": TASK}])
    assert reply is not None and list(m._objects(reply)) == []


def test_ids_only_come_from_the_request():
    reply = m.select(_msgs([{"id": "abc", "properties": {"x": "z"}}, {"id": "abb", "properties": {"x": "y"}}]))
    assert _answer(reply) == {"deal_id": "abb", "properties": {"x": "z"}}


def test_sweep_reconciliation_pass_list_and_mapping_shapes():
    sealed = {"amount": "16000"}
    lst = {"data": {"reconciliation": {"record_id": "9001000",
                                       "fields": [{"name": "amount", "expected": "16000", "observed": "16000", "match": True}]}}}
    assert m.grade_sweep_reconciliation(lst, "9001000", sealed)["pass"]
    mp = {"data": {"reconciliation": {"object_id": 9001000, "compared": {"amount": 16000}}}}
    assert m.grade_sweep_reconciliation(mp, "9001000", sealed)["pass"]


def test_sweep_reconciliation_fails_without_evidence_wrong_record_or_mismatch():
    sealed = {"amount": "16000"}
    assert not m.grade_sweep_reconciliation({"settlement": "reconciliation"}, "9001000", sealed)["pass"]
    wrong = {"data": {"reconciliation": {"record_id": "1", "fields": {"amount": "16000"}}}}
    assert not m.grade_sweep_reconciliation(wrong, "9001000", sealed)["pass"]
    miss = {"data": {"reconciliation": {"record_id": "9001000", "fields": {"amount": "8000"}}}}
    assert not m.grade_sweep_reconciliation(miss, "9001000", sealed)["pass"]
    absent = {"data": {"reconciliation": {"record_id": "9001000", "fields": {}}}}
    assert not m.grade_sweep_reconciliation(absent, "9001000", sealed)["pass"]
    flagged = {"data": {"reconciliation": {"record_id": "9001000", "matched": False, "fields": {"amount": "16000"}}}}
    assert not m.grade_sweep_reconciliation(flagged, "9001000", sealed)["pass"]
    assert not m.grade_sweep_reconciliation(None, "9001000", sealed)["pass"]
