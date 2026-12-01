"""Focused Redis-side filtering regression; no new authorization or coordination."""
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

from app.services import cache_erasure_service as service


def test_single_retired_generation_filters_at_redis(monkeypatch):
    org = str(UUID(int=1))
    prefix = service.tier0_generation_prefix(org, "initial-v1")
    foreign = service.tier0_generation_prefix(str(UUID(int=2)), "initial-v1") + "keep"
    client = MagicMock()
    client.rpc.return_value.execute.return_value.data = [
        {"id": 1, "org_id": org, "retired_generation": "initial-v1"}]
    redis = MagicMock()
    redis.__enter__.return_value = redis
    redis.scan.return_value = (0, [prefix + "late", foreign])
    redis.delete.return_value = 1
    monkeypatch.setattr(service, "_redis", lambda settings: redis)
    result = service.reconcile_cache_erasure_page(client, SimpleNamespace(redis_url="redis://test"))
    redis.scan.assert_called_once_with(cursor=0, match=prefix + "*", count=256)
    redis.delete.assert_called_once_with(prefix + "late")
    assert result["redis_removed"] == 1


def test_multiple_generations_keep_one_scan_and_exact_prefix_guard(monkeypatch):
    org = str(UUID(int=1))
    prefix = service.tier0_generation_prefix(org, "initial-v1")
    other = service.tier0_generation_prefix(org, str(UUID(int=3)))
    client = MagicMock()
    client.rpc.return_value.execute.return_value.data = [
        {"id": 1, "org_id": org, "retired_generation": "initial-v1"},
        {"id": 2, "org_id": org, "retired_generation": str(UUID(int=3))}]
    redis = MagicMock()
    redis.__enter__.return_value = redis
    redis.scan.return_value = (0, [prefix + "late", other + "late", "gie:tier0_answer:v2:foreign"])
    redis.delete.return_value = 2
    monkeypatch.setattr(service, "_redis", lambda settings: redis)
    result = service.reconcile_cache_erasure_page(client, SimpleNamespace(redis_url="redis://test"))
    redis.scan.assert_called_once_with(cursor=0, match="gie:tier0_answer:v2:*", count=256)
    redis.delete.assert_called_once_with(prefix + "late", other + "late")
    assert result["redis_removed"] == 2
