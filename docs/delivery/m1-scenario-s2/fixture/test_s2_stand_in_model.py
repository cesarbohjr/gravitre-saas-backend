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


def test_chooses_smallest_numeric_id_and_restates_first_non_hs_property():
    recs = [{"id": "20", "properties": {"hs_object_id": "20", "dealname": "B", "amount": "5"}},
            {"id": "3", "properties": {"hs_object_id": "3", "dealname": "A", "amount": "7"}}]
    a = _answer(m.select(_msgs(recs)))
    assert a == {"deal_id": "3", "properties": {"amount": "7"}}


def test_reply_has_exactly_one_json_object_and_a_label():
    reply = m.select(_msgs([{"id": "1", "properties": {"dealname": "A"}}]))
    assert reply.startswith(m.LABEL) and len(list(m._objects(reply))) == 1


def test_no_candidate_records_gives_no_json_object():
    reply = m.select([{"role": "user", "content": TASK}])
    assert reply is not None and list(m._objects(reply)) == []


def test_ids_only_come_from_the_request():
    reply = m.select(_msgs([{"id": "abc", "properties": {"dealname": "A"}}, {"id": "abb", "properties": {"x": "y"}}]))
    assert _answer(reply)["deal_id"] == "abb"
