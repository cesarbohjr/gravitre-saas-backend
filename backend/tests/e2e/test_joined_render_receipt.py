"""Regression cases for the provider-free joined render artifact gate."""
from copy import deepcopy

import pytest

from tests.e2e.pcm_governed_core_socket import _validate_joined_render_receipt


def _valid():
    return {
        "sampleRate": 48000,
        "stages": [
            {"stage": i, "wireReplyId": i + 1, "blocks": 4, "firstFrame": 512 * i,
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
