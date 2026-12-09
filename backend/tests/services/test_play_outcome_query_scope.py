from types import SimpleNamespace

from app.plays.outcomes import list_play_business_results


def test_outcome_filters_run_before_limit_and_keep_stable_tie_break():
    rows = [
        {"id": "z", "org_id": "org", "metadata": {"play_key": "other"}, "workflow_run_id": "unrelated"},
        {"id": "y", "org_id": "org", "metadata": {"play_key": "rescue"}, "workflow_run_id": "unrelated"},
        {"id": "x", "org_id": "other", "metadata": {"play_key": "rescue"}, "workflow_run_id": "linked"},
        {"id": "b", "org_id": "org", "metadata": {"play_key": "rescue"}, "workflow_run_id": "linked"},
        {"id": "a", "org_id": "org", "metadata": {"play_key": "rescue"}, "workflow_run_id": "linked"},
    ]

    class Query:
        orders = []
        def select(self, _):
            return self
        def eq(self, key, value):
            rows[:] = [r for r in rows if (r["metadata"]["play_key"] if key == "metadata->>play_key"
                       else r.get(key, "play_business_result")) == value]
            return self
        def in_(self, key, values):
            rows[:] = [r for r in rows if r[key] in values]
            return self
        def order(self, column, **_):
            self.orders.append(column)
            return self
        def limit(self, count):
            del rows[count:]
            return self
        def execute(self):
            return SimpleNamespace(data=rows)

    query = Query()
    result = list_play_business_results(SimpleNamespace(table=lambda _: query), "org", play_key="rescue",
                                        workflow_run_ids={"linked"}, limit=1)
    assert [r["id"] for r in result] == ["b"]
    assert query.orders == ["created_at", "id"]
    assert list_play_business_results(None, "org", workflow_run_ids=set()) == []
