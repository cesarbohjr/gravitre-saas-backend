"""Unit tests for the Phase 2 (conversational-realism) narration helpers."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.services.pipecat_voice.voice_tool_narration import (
    is_write_shaped_tool_name,
    narrate_connector_write_executing,
    narrate_loop_stage,
    narrate_tool_completed,
    narrate_tool_started,
    skip_spoken_tool_progress,
    will_execute_staged_connector_write,
)


class TestNarrateToolStarted:
    def test_connector_status_skips_progress_speech(self) -> None:
        assert skip_spoken_tool_progress("getConnectorStatus") is True
        assert skip_spoken_tool_progress("getPipelineHealth") is False

    def test_internal_lookups_are_not_narrated(self) -> None:
        """Gravitre's own preparation ("Let me check your knowledge base.") is
        not the user's business work and is never spoken."""
        for name in ("searchKnowledgeBase", "recallMemory", "webSearch", "internet_research"):
            assert skip_spoken_tool_progress(name) is True, name
        for name in ("searchCrmRecords", "listOpportunities", "getCalendarEvents"):
            assert skip_spoken_tool_progress(name) is False, name
    def test_known_friendly_tool_name_maps_to_hand_tuned_phrase(self) -> None:
        assert narrate_tool_started("getPipelineHealth") == "Let me check your pipeline."

    def test_unknown_camel_case_tool_falls_back_to_generic_humanizer(self) -> None:
        assert narrate_tool_started("checkInvoiceStatus") == "Let me check invoice status."

    def test_unknown_snake_case_tool_falls_back_to_generic_humanizer(self) -> None:
        assert narrate_tool_started("check_invoice_status") == "Let me check invoice status."

    def test_empty_tool_name_still_returns_a_safe_generic_phrase(self) -> None:
        assert narrate_tool_started("") == "Let me check that."

    def test_read_verb_is_not_doubled_in_spoken_output(self) -> None:
        """Heard in production 2026-09-08: "Let me check get workflow runs."

        "Let me check" already supplies the verb, so repeating the tool name's own
        read verb produced ungrammatical speech.
        """
        assert narrate_tool_started("getWorkflowRuns") == "Let me check workflow runs."
        assert narrate_tool_started("listOpenTickets") == "Let me check open tickets."
        assert narrate_tool_started("fetch_account_owner") == "Let me check account owner."

    def test_verb_only_tool_name_is_not_stripped_to_nothing(self) -> None:
        """Stripping the sole word would collapse a real name to "that"."""
        assert narrate_tool_started("get") == "Let me check get."
        assert narrate_tool_started("search") == "Let me check search."

    def test_write_shaped_tools_are_unaffected_by_verb_stripping(self) -> None:
        assert narrate_tool_started("updateDealStage") == "I'm updating that now."

    def test_non_verb_first_word_is_preserved(self) -> None:
        assert narrate_tool_started("invoiceStatusReport") == (
            "Let me check invoice status report."
        )


class TestNarrateToolCompleted:
    def test_non_dict_output_is_never_narrated(self) -> None:
        assert narrate_tool_completed("anyTool", "raw string") is None
        assert narrate_tool_completed("anyTool", None) is None
        assert narrate_tool_completed("anyTool", [1, 2, 3]) is None

    def test_list_result_key_produces_a_real_count(self) -> None:
        assert narrate_tool_completed("listOpportunities", {"results": [1, 2, 3]}) == "I found 3 opportunities."
        assert narrate_tool_completed("searchCrmRecords", {"contacts": [1]}) == "I found one contact."

    def test_count_key_produces_a_real_count(self) -> None:
        assert narrate_tool_completed("listDeals", {"totalResults": 7}) == "I found 7 deals."

    def test_a_count_that_names_nothing_is_not_spoken(self) -> None:
        """Live email test 2026-10-11: "I found 5 of them." told the user nothing."""
        assert narrate_tool_completed("x", {"totalResults": 7}) is None
        assert narrate_tool_completed("searchKnowledgeBase", {"results": [1, 2, 3, 4, 5]}) is None

    def test_zero_results_is_silence_not_a_fake_finding(self) -> None:
        assert narrate_tool_completed("x", {"results": []}) is None
        assert narrate_tool_completed("x", {"totalResults": 0}) is None

    def test_explicit_failure_flag_produces_honest_error_narration(self) -> None:
        out = narrate_tool_completed("updateDeal", {"success": False, "error": "vendor rejected it"})
        assert out == "I couldn't finish that step — vendor rejected it."

    def test_error_key_alone_without_explicit_success_flag_still_narrates_failure(self) -> None:
        out = narrate_tool_completed("updateDeal", {"error": "timeout"})
        assert out == "I couldn't finish that step — timeout."

    def test_failure_with_no_message_falls_back_to_tool_name(self) -> None:
        out = narrate_tool_completed("getConnectorStatus", {"success": False})
        assert out == "I couldn't finish that check on your connections."



    def test_raw_backend_error_is_not_spoken(self) -> None:
        out = narrate_tool_completed(
            "updateDeal",
            {"success": False, "error": "SQLSTATE 57014 statement timeout"},
        )
        assert out == "I couldn't finish that step."
        assert "SQLSTATE" not in out

    def test_opaque_shape_with_no_recognizable_key_stays_silent(self) -> None:
        """MUTATION PROOF: this must return None, never an invented sentence —
        a shape narrate_tool_completed doesn't understand must never be
        spoken as if it were a real finding.
        """
        assert narrate_tool_completed("getConnectorStatus", {"status": "connected"}) is None


class TestIsWriteShapedToolName:
    def test_known_write_verbs_are_detected(self) -> None:
        for name in (
            "updateDealStage",
            "createContact",
            "sendEmail",
            "deleteRecord",
            "moveDealStage",
            "cancelMeeting",
        ):
            assert is_write_shaped_tool_name(name) is True, name

    def test_read_shaped_names_are_not_flagged_as_writes(self) -> None:
        for name in ("getPipelineHealth", "listOpportunities", "searchKnowledgeBase"):
            assert is_write_shaped_tool_name(name) is False, name


class TestPhase3ExecutingSpeech:
    def test_write_shaped_tool_start_speaks_executing_not_checking(self) -> None:
        """MUTATION PROOF: a write tool must say 'I'm updating that now' —
        not the read-shaped 'Let me check' phrasing, which would misstate
        real in-progress execution as a mere lookup.
        """
        assert narrate_tool_started("updateDealStage") == "I'm updating that now."

    def test_read_shaped_tool_start_still_uses_checking_phrasing(self) -> None:
        assert narrate_tool_started("getPipelineHealth") == "Let me check your pipeline."


class TestPhase3ConfirmedSpeech:
    def test_vendor_qualified_write_keeps_acceptance_and_proof_distinct(self):
        tool = "freshservice.tickets.update_status"
        assert is_write_shaped_tool_name(tool)
        accepted = narrate_tool_completed(tool, {"success": True, "id": "ticket-1"})
        assert "accepted" in accepted and "confirming" in accepted
        assert "sent" not in accepted.lower() and "done" not in accepted.lower()
        verified = narrate_tool_completed(tool, {"success": True, "verification": {
            "verified": True, "method": "entity_get", "read_action": "freshservice.tickets.get"}})
        assert verified == "Done, that went through."

    def test_write_success_with_real_stage_field_is_narrated_honestly(self) -> None:
        out = narrate_tool_completed(
            "moveDealStage", {"success": True, "stage": "Negotiation", "verification": {"verified": True, "method": "entity_get", "read_action": "crm.deals.get"}}
        )
        assert out == "Done — I moved it to Negotiation."

    def test_write_acceptance_without_proof_is_never_called_done(self) -> None:
        out = narrate_tool_completed("moveDealStage", {"success": True, "stage": "Negotiation"})
        assert out is not None and "done" not in out.lower()
        assert "confirming" in out

    def test_write_success_with_no_specific_field_gets_generic_honest_confirmation(self) -> None:
        """MUTATION PROOF: with no real field to read back, the sentence must
        stay generic ('Done, that went through') rather than inventing a
        specific-sounding detail ('Done, I moved Acme to Negotiation') that
        was never actually in the tool's own output.
        """
        out = narrate_tool_completed("updateDealStage", {"success": True, "verification": {"verified": True, "method": "entity_get", "read_action": "crm.deals.get"}})
        assert out == "Done, that went through."

    def test_write_success_is_never_claimed_before_a_real_returned_observation(self) -> None:
        """MUTATION PROOF (HARD CONSTRAINT): success=True is required in the
        REAL output dict — there is no code path in this function that can
        produce a CONFIRMED sentence from anything else (no default-True,
        no inference from tool name alone).
        """
        assert narrate_tool_completed("updateDealStage", {}) is None
        assert narrate_tool_completed("updateDealStage", {"success": None}) is None


def _staged_confirm_state(**overrides: object) -> dict:
    pending: dict = {
        "type": "connector_action",
        "status": "awaiting_confirm",
        "params": {"label": "Create contact list Q3 Leads"},
    }
    pending.update(overrides)
    return {"pending_task": pending}


class TestWillExecuteStagedConnectorWrite:
    def test_confirm_message_on_staged_awaiting_confirm_write_is_true(self) -> None:
        assert will_execute_staged_connector_write(_staged_confirm_state(), "yes") is True

    def test_alternate_confirm_phrasing_is_also_true(self) -> None:
        for msg in ("confirm", "go ahead", "do it", "sounds good", "run", "execute"):
            assert will_execute_staged_connector_write(_staged_confirm_state(), msg) is True, msg

    def test_no_task_state_is_false(self) -> None:
        assert will_execute_staged_connector_write(None, "yes") is False

    def test_no_pending_task_is_false(self) -> None:
        assert will_execute_staged_connector_write({}, "yes") is False

    def test_non_connector_action_pending_type_is_false(self) -> None:
        """MUTATION PROOF: a strategic-plan or orchestration pending_task must
        never trigger connector-write EXECUTING speech — different shape,
        different (unmodeled) execution semantics.
        """
        state = _staged_confirm_state(type="connector_orchestration")
        assert will_execute_staged_connector_write(state, "yes") is False

    def test_awaiting_admin_approval_status_is_false(self) -> None:
        """MUTATION PROOF (HARD CONSTRAINT): the user cannot approve this
        themselves — confirming it only sends it for admin approval, it
        never reaches execute_plan() on this turn.
        """
        state = _staged_confirm_state(status="awaiting_admin_approval")
        assert will_execute_staged_connector_write(state, "yes") is False

    def test_awaiting_params_status_is_false(self) -> None:
        state = _staged_confirm_state(status="awaiting_params")
        assert will_execute_staged_connector_write(state, "yes") is False

    def test_non_confirm_message_is_false(self) -> None:
        assert (
            will_execute_staged_connector_write(_staged_confirm_state(), "what's the subject line?")
            is False
        )

    def test_empty_message_is_false(self) -> None:
        assert will_execute_staged_connector_write(_staged_confirm_state(), "") is False

    def test_active_hold_prompt_is_false(self) -> None:
        """MUTATION PROOF: a hold-prompt turn resolves to abandon/proceed
        logic in conversation_turn_controller.py, not a direct execute — a
        bare 'yes' there is not the same confirmation this gate models.
        """
        state = _staged_confirm_state()
        state["pending_hold_prompt"] = True
        assert will_execute_staged_connector_write(state, "yes") is False

    def test_fast_classifier_disagreement_overrides_the_raw_regex_match(self) -> None:
        """MUTATION PROOF: even though CONFIRM_PATTERN matches, if the real
        deterministic classifier used by the connector turn controller
        explicitly disagrees (reject/modify/clarify/etc.), this must stay
        False rather than trust the regex alone.
        """
        with patch(
            "app.services.pending_reply_classifier.classify_pending_reply_fast",
            return_value="modify",
        ):
            assert will_execute_staged_connector_write(_staged_confirm_state(), "confirm") is False

    def test_fast_classifier_returning_none_still_allows_true(self) -> None:
        """The real classifier returns None when it can't decide deterministically
        (falls through to an async LLM call elsewhere) — that must not block
        a message that otherwise clearly matches the confirm gate.
        """
        with patch(
            "app.services.pending_reply_classifier.classify_pending_reply_fast",
            return_value=None,
        ):
            assert will_execute_staged_connector_write(_staged_confirm_state(), "yes") is True


class TestNarrateConnectorWriteExecuting:
    def test_known_write_verb_label_is_silent_until_verified(self) -> None:
        assert narrate_connector_write_executing("Create contact list Q3 Leads") == ""

    def test_send_verb_label_is_silent_until_verified(self) -> None:
        assert narrate_connector_write_executing("Send email to Sarah") == ""

    def test_no_label_does_not_invent_one_moment(self) -> None:
        assert narrate_connector_write_executing(None) == ""
        assert narrate_connector_write_executing("") == ""

    def test_unmatched_label_never_speaks_im_that_now(self) -> None:
        out = narrate_connector_write_executing("Zendesk Ticket Escalation")
        assert out == ""
        assert "I'm that now" not in out


class TestNarrateLoopStage:
    def test_plan_without_execute_act_does_not_claim_execution(self) -> None:
        from app.services.cognitive_loop_controller import CognitiveLoopController
        from app.services.intent_gateway import GatewayDecision

        ctl = CognitiveLoopController(settings=MagicMock())
        trace = ctl.begin(
            message="Show me the complete plan. Don't execute without my approval.",
            spoken_mode=True,
        )
        ctl.mark_perceive(
            trace,
            GatewayDecision(action="fallthrough", reason="operator_task_shaped"),
        )
        spoken = narrate_loop_stage("PLAN", trace=trace)
        assert spoken is not None
        assert "nothing has run" in spoken.lower()
        assert narrate_loop_stage("ACT", trace=trace) is None
        assert narrate_loop_stage("LEARN", trace=trace) is None


def test_invalid_count_is_not_spoken_as_a_finding():
    for count in (True, False, -1, -7, 0):
        assert narrate_tool_completed("listDeals", {"totalResults": count}) is None
    assert narrate_tool_completed("listDeals", {"totalResults": 1}) == "I found one deal."


def test_a_start_held_for_the_persons_yes_is_not_spoken_as_a_failure() -> None:
    from app.operators.assistant_sse import format_react_tool_output

    held = {"success": False, "error_code": "write_approval_required", "pending_approval": True,
            "error": "Approval required"}
    assert narrate_tool_completed("assistant_start_goal", held) is None
    assert narrate_tool_completed("startGoal", format_react_tool_output("assistant_start_goal", held)) is None
    assert "couldn't finish" in (narrate_tool_completed("startGoal", {"success": False, "error": "It broke"}) or "")
