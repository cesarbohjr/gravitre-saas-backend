"""Regression cases for the provider-free joined render artifact gate."""
from copy import deepcopy
import json

import pytest

from tests.e2e.pcm_governed_core_socket import _joined_render_receipt_bytes, _validate_joined_render_receipt


def _valid():
    return {
        "sampleRate": 48000,
        "clippedInputFrame": 900,
        "stages": [
            {"stage": i, "wireReplyId": i + 1, "blocks": 4, "ingressFrame": 512 * i, "firstFrame": 512 * i,
             "lastFrame": 512 * i + 384}
            for i in range(3)
        ],
    }


def test_valid_joined_render_receipt():
    receipt = _valid()
    assert _validate_joined_render_receipt(receipt) is receipt


@pytest.mark.parametrize(("section", "key", "value"), [
    (None, "pcm16", "disallowed"),
    (None, "sampleRate", 0),
    (None, "stages", []),
    (None, "stages", None),
    (None, "clippedInputFrame", True),
    (None, "clippedInputFrame", 512),
    (None, "clippedInputFrame", 1024),
    (None, "clippedInputFrame", 2000),
    (0, "ingressFrame", 64),
    (1, "ingressFrame", 300),
    (2, "firstFrame", 1000),
    (1, "stage", 0),
    (1, "wireReplyId", 1),
    (1, "wireReplyId", True),
    (1, "wireReplyId", 2**53),
    (1, "firstFrame", 384),
    (1, "lastFrame", 895),
    (1, "lastFrame", 4800001),
    (1, "blocks", 2),
    (1, "blocks", 5000),
    (1, "transcript", "disallowed"),
])
def test_rejects_wrong_joined_render_receipt(section, key, value):
    receipt = _valid()
    target = receipt if section is None else receipt["stages"][section]
    target[key] = deepcopy(value)
    with pytest.raises(AssertionError):
        _validate_joined_render_receipt(receipt)


def test_archived_joined_render_receipt_is_one_json_object():
    receipt = _valid()
    raw = _joined_render_receipt_bytes(receipt, "a" * 40, 1)
    assert raw.endswith(b"}\n") and raw.count(b"\n") == 1
    assert json.loads(raw) == {
        "schema": "gravitre.joined-pcm-render.v2",
        "sourceSha": "a" * 40,
        "clippedUnfinalizedTurns": 1,
        **receipt,
    }
