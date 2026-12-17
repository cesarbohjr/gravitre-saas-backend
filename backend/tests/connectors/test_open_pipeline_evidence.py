"""Provider open-stage selection is fail-closed, including custom stages."""
from app.connectors.open_pipeline_evidence import filter_open_pipeline


def test_only_unique_provider_confirmed_open_records_enter_selection():
    stages = {"results": [{"id": "p", "stages": [
        {"id": "123", "metadata": {"isClosed": "false"}},
        {"id": "closed", "metadata": {"isClosed": "true"}},
        {"id": "unknown", "metadata": {}},
        {"id": "duplicated", "metadata": {"isClosed": "false"}},
        {"id": "duplicated", "metadata": {"isClosed": "true"}},
    ]}, {"id": "other", "stages": [{"id": "123", "metadata": {"isClosed": "true"}}]}]}
    def row(i, stage, pipeline="p"):
        return {"id": str(i), "properties": {"pipeline": pipeline, "dealstage": stage}}
    rows = [row(1,"closed"),row(2,"123"),row(3,"unknown"),row(4,"123","other"),
            row(5,"123",""),row(6,"duplicated"),row(7,"123"),row(7,"123")]
    census = {"results": rows, "coverage": {"complete": True}, "truncated": False}
    result = filter_open_pipeline(census, stages)
    assert result["results"] == [rows[1]]
    assert result["total"] == 1 and result["coverage"]["excluded"] == 7
    assert filter_open_pipeline(census, {})["results"] == []
    truncated = filter_open_pipeline({**census, "truncated": True}, stages)
    assert truncated["results"] == [rows[1]] and truncated["total"] is None
