import json

import pytest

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


def _recon(**over):
    base = {"record_id": "9001000", "read_action": "hubspot.deals.get", "invoke_action": "hubspot.deals.update",
            "method": "stale_sweep_sealed_readback",
            "fields": [{"name": "amount", "sealed": "16000", "observed": "16000", "match": True}], "matched": True}
    base.update(over)
    return {"success": True, "settlement": "reconciliation", "data": {"reconciliation": base}}


def test_sweep_reconciliation_pass_on_accepted_shape():
    assert m.grade_sweep_reconciliation(_recon(), "9001000", {"amount": "16000"})["pass"]


def test_sweep_reconciliation_fails_on_any_deviation():
    sealed = {"amount": "16000"}
    g = m.grade_sweep_reconciliation
    assert not g({"settlement": "reconciliation"}, "9001000", sealed)["pass"]
    assert not g(None, "9001000", sealed)["pass"]
    assert not g(_recon(record_id="1"), "9001000", sealed)["pass"]
    assert not g(_recon(matched=False), "9001000", sealed)["pass"]
    assert not g(_recon(method="entity_get+field_assert"), "9001000", sealed)["pass"]
    assert not g(_recon(fields={"amount": "16000"}), "9001000", sealed)["pass"]  # former lenient mapping shape
    assert not g(_recon(fields=[]), "9001000", sealed)["pass"]
    assert not g(_recon(fields=[{"name": "amount", "sealed": "16000", "observed": "8000", "match": False}]),
                 "9001000", sealed)["pass"]
    assert not g(_recon(fields=[{"name": "amount", "sealed": "16000", "observed": "16000", "match": "yes"}]),
                 "9001000", sealed)["pass"]
    assert not g(_recon(fields=[{"name": "amount", "observed": "16000", "match": True}]), "9001000", sealed)["pass"]
    two = [{"name": "amount", "sealed": "16000", "observed": "16000", "match": True}] * 2
    assert not g(_recon(fields=two), "9001000", sealed)["pass"]
    assert not g(_recon(), "9001000", {"amount": "16000", "dealstage": "closedwon"})["pass"]  # partial readback
    rec = _recon()
    del rec["data"]["reconciliation"]["read_action"]
    assert not g(rec, "9001000", sealed)["pass"]


# --- R6 (proposed): stage-guarded selection, only from this run's stage catalog -----------------------------------

STAGE_TASK = ("Summarize.\n\nEnd your answer with one JSON object with exactly these keys: properties. In properties, "
              "set pipeline to a pipeline id and dealstage to the id of a stage the pipeline stages read earlier in "
              "this run lists as open (is_closed false) in that pipeline.")
MEETING = {"id": "7001", "properties": {"hs_meeting_title": "Northwind kickoff", "hs_meeting_outcome": "COMPLETED"}}


def _cat(*pipelines):
    return {"results": [], "stage_catalog": {"vendor": "x", "connector_id": "c", "pipelines": list(pipelines)}}


def _pipe(pid, *stages):
    return {"id": pid, "label": pid, "stages": [{"id": i, "label": i, "is_closed": c, "order": o} for i, c, o in stages]}


def _stage_msgs(*reads, task=STAGE_TASK):
    return [{"role": "user", "content": task + "".join("\nRead: " + json.dumps(r) for r in reads)}]


def test_r6_takes_the_lowest_order_open_stage_of_the_one_open_pipeline_and_the_record_title():
    cat = _cat(_pipe("p-9", ("won", True, 0), ("s-b", False, 3), ("s-a", False, 2), ("lost", True, 1)))
    a = _answer(m.select(_stage_msgs({"results": [MEETING]}, cat)))
    assert a == {"properties": {"pipeline": "p-9", "dealstage": "s-a", "dealname": "Northwind kickoff"}}


def test_r6_ids_and_names_come_only_from_the_read():
    cat = _cat(_pipe("zz", ("q1", False, 0)))
    rec = {"id": "5", "properties": {"subject_title": "Other title"}}
    a = _answer(m.select(_stage_msgs({"results": [rec]}, cat)))
    assert a == {"properties": {"pipeline": "zz", "dealstage": "q1", "dealname": "Other title"}}



@pytest.mark.parametrize("reads", [
    [{"results": [MEETING]}],                                                              # no catalog
    [{"results": [MEETING]}, _cat(_pipe("a", ("s", False, 0))), _cat(_pipe("b", ("t", False, 0)))],  # two catalogs
    [{"results": [MEETING]}, _cat(_pipe("a", ("s", False, 0)), _pipe("b", ("t", False, 0)))],  # two open pipelines
    [{"results": [MEETING]}, _cat(_pipe("a", ("s", True, 0), ("u", None, 1)))],             # nothing exactly open
    [{"results": [MEETING]}, _cat(_pipe("a", ("s", False, None)))],                         # missing order
    [{"results": [MEETING]}, _cat(_pipe("a", ("s", False, 1), ("t", False, 1)))],           # tie
    [{"results": [{"id": "1", "properties": {"a_title": "x", "b_title": "y"}}]}, _cat(_pipe("a", ("s", False, 0)))],
    [{"results": [{"id": "1", "properties": {"note": "x"}}]}, _cat(_pipe("a", ("s", False, 0)))],  # no title
])
def test_r6_gives_no_json_object_unless_exactly_one_open_choice(reads):
    reply = m.select(_stage_msgs(*reads))
    assert reply is not None and "{" not in reply


def test_without_the_stage_sentence_r1_to_r5_are_unchanged():
    recs = [{"id": "20", "properties": {"dealname": "B", "amount": "5"}},
            {"id": "3", "properties": {"dealname": "A", "amount": "7"}}]
    with_catalog = _msgs(recs) + [{"role": "user", "content": json.dumps(_cat(_pipe("a", ("s", False, 0))))}]
    assert m.select(with_catalog) == m.select(_msgs(recs))
    assert _answer(m.select(_msgs(recs))) == {"deal_id": "3", "properties": {"amount": "5"}}
