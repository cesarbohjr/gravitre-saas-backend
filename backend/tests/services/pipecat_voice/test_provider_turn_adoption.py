"""Provider-bound speculative adoption must fail closed before committed EOT."""
from unittest.mock import MagicMock
from app.services.pipecat_voice.speculative_generation import SpeculativeGenerationCoordinator


def pending(coordinator):
    run = MagicMock()
    run.consumed = False
    run.text = "same transcript"
    coordinator.set_run(run)
    return run


def test_eager_without_commit_cannot_be_adopted():
    c = SpeculativeGenerationCoordinator(require_committed_provider_turn=True)
    c.begin_provider_candidate(("socket", 1))
    run = pending(c)
    assert c.adopt("same transcript") is None
    run.cancel.assert_called_once()
    assert c.last_reject_reason == "provider_turn_uncommitted"


def test_resume_invalidates_even_when_words_do_not_change():
    c = SpeculativeGenerationCoordinator(require_committed_provider_turn=True)
    c.begin_provider_candidate(("socket", 1))
    run = pending(c)
    c.invalidate_provider_candidate()
    c.commit_provider_candidate(("socket", 1))
    assert c.adopt("same transcript") is None
    run.cancel.assert_called_once()


def test_reconnect_or_other_turn_cannot_commit_old_run():
    c = SpeculativeGenerationCoordinator(require_committed_provider_turn=True)
    c.begin_provider_candidate(("socket-a", 1))
    run = pending(c)
    c.commit_provider_candidate(("socket-b", 1))
    assert c.adopt("same transcript") is None
    run.cancel.assert_called_once()


def test_matching_provider_identity_still_requires_strict_revision_check():
    c = SpeculativeGenerationCoordinator(require_committed_provider_turn=True)
    c.begin_provider_candidate(("socket", 1))
    run = pending(c)
    c.commit_provider_candidate(("socket", 1))
    c._reject_reason = MagicMock(return_value="versions_unknown")
    assert c.adopt("same transcript", prefix_max_extra_words=3) is None
    assert c._reject_reason.call_args.kwargs["strict"] is True
    assert c._reject_reason.call_args.kwargs["prefix_max_extra_words"] == 0
    run.cancel.assert_called_once()
