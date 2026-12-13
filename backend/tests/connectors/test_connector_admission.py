"""One connector token per provider request when a write is admitted before dispatch (F1)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.connectors import rate_limit
from app.connectors.rate_limit import (
    RateLimitError,
    clear_connector_admission,
    enforce_rate_limit,
    note_connector_admitted,
)

ORG, CID = "org-1", "conn-1"


class Bucket:
    def __init__(self, tokens: int):
        self.tokens, self.calls = tokens, 0

    def rpc(self, name, args):
        assert name == "consume_connector_token"
        self.calls += 1
        allowed = self.tokens > 0
        self.tokens -= int(allowed)
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=allowed))


@pytest.fixture(autouse=True)
def _clean():
    clear_connector_admission()
    yield
    clear_connector_admission()


def test_admitted_request_does_not_take_a_second_token():
    bucket = Bucket(1)
    enforce_rate_limit(bucket, ORG, "freshservice", "freshservice", CID)  # admission
    note_connector_admitted(ORG, "freshservice", "freshservice", CID)
    enforce_rate_limit(bucket, ORG, "freshservice", "freshservice", CID)  # the executor's own check
    assert (bucket.calls, bucket.tokens) == (1, 0)


def test_admission_is_used_once():
    bucket = Bucket(1)
    note_connector_admitted(ORG, "freshservice", "freshservice", CID)
    enforce_rate_limit(bucket, ORG, "freshservice", "freshservice", CID)
    enforce_rate_limit(bucket, ORG, "freshservice", "freshservice", CID)  # a second request pays
    assert bucket.calls == 1 and bucket.tokens == 0
    with pytest.raises(RateLimitError):
        enforce_rate_limit(bucket, ORG, "freshservice", "freshservice", CID)


@pytest.mark.parametrize("other", [
    ("org-2", "freshservice", "freshservice", CID),
    (ORG, "slack", "slack", CID),
    (ORG, "freshservice", "freshservice", "conn-2"),
])
def test_admission_covers_only_the_same_org_connector_and_step(other):
    bucket = Bucket(1)
    note_connector_admitted(ORG, "freshservice", "freshservice", CID)
    enforce_rate_limit(bucket, *other)
    assert bucket.calls == 1
    assert rate_limit._admitted.get() == (ORG, "freshservice", "freshservice", CID)


def test_cleared_admission_is_not_used():
    bucket = Bucket(0)
    note_connector_admitted(ORG, "freshservice", "freshservice", CID)
    clear_connector_admission()
    with pytest.raises(RateLimitError):
        enforce_rate_limit(bucket, ORG, "freshservice", "freshservice", CID)
