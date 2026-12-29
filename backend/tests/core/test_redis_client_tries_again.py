"""A process that couldn't reach Redis once tries again after a few seconds, not only after its own restart."""
import redis

from app.core import redis_client


class _Line:
    up = False
    tries = 0

    def ping(self):
        type(self).tries += 1
        if not self.up:
            raise ConnectionError("down")


def test_a_short_outage_is_not_remembered_until_the_restart(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(redis_client, "_failed", {})
    monkeypatch.setattr(redis_client, "_clients", {})
    monkeypatch.setattr(redis_client.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(redis.Redis, "from_url", lambda *a, **k: _Line())
    settings = type("S", (), {"redis_url": "redis://here"})()
    assert redis_client.get_sync_redis(settings) is None
    monkeypatch.setattr(_Line, "up", True)
    assert redis_client.get_sync_redis(settings) is None and _Line.tries == 1  # Not asked on every call.
    now[0] += redis_client._TRY_AGAIN_AFTER_S + 0.1
    assert redis_client.get_sync_redis(settings) is not None
    # The app keeps one cache service for as long as it runs. It must find Redis again too.
    from app.services.cache_service import CacheService

    monkeypatch.setattr(redis_client, "_clients", {})
    monkeypatch.setattr(_Line, "up", False)
    kept = CacheService(settings)
    assert kept._redis is None
    monkeypatch.setattr(_Line, "up", True)
    now[0] += redis_client._TRY_AGAIN_AFTER_S + 0.1
    assert kept._redis is not None
