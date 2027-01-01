"""Module D — Gravitre Voice Layer unit tests."""
from __future__ import annotations

import pytest

from app.services.gravitre_voice import (
    CHEV_TERMS,
    GRAVITRE_VOICE_RULES,
    HOUSE_PHRASING,
    VOICE_SECTION_HEADER,
    anti_repeat_prompt_section,
    repeated_request_prompt_section,
    apply_voice,
    chev_term,
    detect_channel_override_integration,
    detect_correction_phrase,
    domain_focus_section,
    format_operator_message,
    format_outcome_digest,
    humor_permitted,
    voice_system_prompt_section,
)


def test_detect_correction_phrase_and_house_line():
    snip = detect_correction_phrase("Actually use HubSpot instead of Apollo")
    assert snip is not None
    assert "HubSpot" in snip
    assert detect_correction_phrase("What connectors are connected?") is None
    msg = format_operator_message("correction_ack", correction=snip)
    assert "Got it" in msg
    assert "HubSpot" in msg


def test_detect_channel_override_no_use_gmail():
    assert detect_channel_override_integration("No use Gmail.") == "gmail"
    snip = detect_correction_phrase("No use Gmail.")
    assert snip is not None
    assert "Gmail" in snip


def test_detect_channel_override_use_not_hubspot():
    assert detect_channel_override_integration("use gmail not hubspot") == "gmail"


def test_anti_repeat_prompt_section():
    section = anti_repeat_prompt_section(
        [
            "Short",
            "Connected HubSpot looks Healthy and Executable for list create.",
            "Next move: approve the pending write and re-run.",
        ]
    )
    assert "## Anti-repeat" in section
    assert "Connected HubSpot" in section
    assert "provide that content again" in section
    assert "repeat that wording" in section
    assert "never authorizes repeating a tool call or a mutating action" in section
    assert anti_repeat_prompt_section(["hi"]) == ""


def test_voice_section_contains_chev_and_core_traits():
    section = voice_system_prompt_section()
    assert section.startswith(VOICE_SECTION_HEADER)
    assert "Connected" in section
    assert "Healthy" in section
    assert "Executable" in section
    assert "Verified" in section
    assert "I think" in section
    assert "over-apologize" in section or "Never over-apologize" in section
    assert "Confidence register" in section
    assert "Humor budget" in section
    assert HOUSE_PHRASING["insufficient_info"] in section
    assert len(GRAVITRE_VOICE_RULES) >= 8


def test_repeated_request_is_fresh_but_history_is_not_executable_authority():
    original = 'Please rewrite this welcome note: Welcome to the team, Alex.'
    repeated = 'please rewrite this welcome note welcome to the team alex'
    history = [{'role': 'user', 'content': original},
               {'role': 'assistant', 'content': 'The warmer version is in my last message.'}]
    section = repeated_request_prompt_section(repeated, history)
    assert 'provide the requested content in full' in section
    assert 'fresh authorization' in section
    assert original not in section  # Never interpolate untrusted history into policy.
    assert repeated_request_prompt_section('Send it to Alex', history) == ''
    assert repeated_request_prompt_section(repeated, [{'role': 'assistant', 'content': original}]) == ''
    assert repeated_request_prompt_section('', history) == ''
    assert repeated_request_prompt_section(repeated, [{'role':'user', 'content':None}]) == ''


def test_apply_voice_idempotent():
    base = "ROLE: Help the user manage Agents."
    once = apply_voice(base)
    twice = apply_voice(once)
    assert once.count(VOICE_SECTION_HEADER) == 1
    assert twice.count(VOICE_SECTION_HEADER) == 1
    assert once == twice


def test_apply_voice_keeps_everything_that_comes_after_the_voice_section():
    # An agent's sources, briefing and rules all come after it, and were dropped.
    prompt = f"You are Ana.\n\n{voice_system_prompt_section().strip()}\n\n## Your Internal Knowledge\n- Refunds take 5 days\n\n## Rules\nNever guess."
    out = apply_voice(prompt)
    assert "- Refunds take 5 days" in out and out.index("You are Ana.") < out.index("## Rules\nNever guess.")
    assert out.count(VOICE_SECTION_HEADER) == 1 and apply_voice(out) == out


@pytest.mark.parametrize("text", [
    "# Brand guide\n## Voice\nWe say hello first.\nVOICE: plain.\nRefunds take 5 days.",
    "- [Guardrail] Brand: Follow the style guide.\nVOICE: warm and plain\n- [Guardrail] Refunds: Never promise a refund.",
])
def test_apply_voice_leaves_a_customers_own_words_about_voice_alone(text):
    assert text in apply_voice(f"{voice_system_prompt_section().strip()}\n\n{text}\n\n## Rules")


def test_chev_term_canonical():
    assert chev_term("connected") == "Connected"
    assert chev_term("HEALTHY") == "Healthy"
    assert chev_term("executable") == "Executable"
    assert chev_term("verified") == "Verified"
    assert set(CHEV_TERMS) >= {"connected", "healthy", "executable", "verified"}


def test_format_tool_error_uses_connected_vocab():
    msg = format_operator_message(
        "tool_error",
        error_code="connector_not_connected",
        integration="slack",
    )
    assert "isn't connected" in msg
    assert "Slack" in msg


def test_format_pending_plan_cancelled():
    assert "Cancelled" in format_operator_message("pending_plan_cancelled")


def test_domain_focus_never_replaces_voice_header():
    section = domain_focus_section("Focus on pipeline and conversion.")
    assert section.startswith("## Domain focus")
    assert VOICE_SECTION_HEADER not in section


def test_notification_run_title_body():
    title = format_operator_message(
        "notification_run_title", status="failed", source="chat"
    )
    assert "failed" in title.lower()
    body = format_operator_message(
        "notification_run_body",
        status="completed",
        verified_summary="List created in HubSpot",
    )
    assert "List created" in body


def test_notification_failure_body_uses_blocked_register():
    body = format_operator_message(
        "notification_run_body",
        status="failed",
        error_summary="step blew up",
    )
    assert body.startswith("I'm stuck on this one.")
    assert "step blew up" in body
    assert "Open the failed run" in body


def test_format_confidence_for_voice_labels_estimates():
    from app.services.gravitre_voice import format_confidence_for_voice

    text = format_confidence_for_voice(0.72, is_estimate=True)
    assert text.startswith("Estimate —")
    assert "72%" in text


def test_format_operator_message_intercepts_numeric_confidence():
    text = format_operator_message("success_win", confidence=0.9, confidence_is_estimate=True)
    assert text.startswith("Estimate —")
    assert "90%" in text


def test_failure_alert_kinds():
    title = format_operator_message("failure_alert_title", label="gmail", repeated=True)
    assert "Repeated" in title and "gmail" in title
    body = format_operator_message(
        "failure_alert_body", blocker="auth expired", failure_count=3
    )
    assert body.startswith("I'm stuck on this one.")
    assert "auth expired" in body


def test_connector_connect_to_run_house_style():
    msg = format_operator_message(
        "connector_connect_to_run",
        integration="slack",
        confidence_register="blocked",
    )
    assert "Connect Slack" in msg
    assert "Settings → Connectors" in msg
    assert "/connectors" not in msg
    assert "in Gravitre" not in msg


def test_canvas_write_blocked_kind():
    msg = format_operator_message("canvas_write_blocked", allow_humor=True)
    assert "can't run this step" in msg
    assert "required_approvals" not in msg
    assert humor_permitted(kind="canvas_write_blocked", allow_humor=True) is False


def test_humor_forbidden_on_write_approval():
    assert humor_permitted(kind="write_approval", allow_humor=True) is False
    assert humor_permitted(kind="success_win", allow_humor=True) is True
    assert humor_permitted(kind="success_win", allow_humor=False) is False


def test_success_win_humor_budget():
    sober = format_operator_message("success_win", allow_humor=False)
    light = format_operator_message("success_win", allow_humor=True)
    assert sober == HOUSE_PHRASING["success_win"]
    assert light == HOUSE_PHRASING["success_win_light"]


def test_estimate_register_prefix():
    msg = format_operator_message(
        "estimate",
        detail="pipeline is thinning this week.",
        confidence_register="estimate",
    )
    assert msg.startswith("Estimate —")
    assert "connected so far" in msg


def test_insufficient_info_house_phrase():
    assert format_operator_message("insufficient_info") == HOUSE_PHRASING["insufficient_info"]


def test_format_outcome_digest_shapes_real_outcomes():
    text = format_outcome_digest(
        [
            {
                "status": "failed",
                "summary": "Write blocked: this canvas step needs an approved run.",
                "source": "api",
                "run_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            },
            {
                "status": "completed",
                "summary": "List created in Apollo",
                "source": "api",
                "verified": True,
            },
        ],
        title="Executive Digest",
        period_label="Last 24 hours",
        allow_humor=False,
    )
    assert "Executive Digest" in text
    assert "1 completed · 1 failed" in text
    assert "Write blocked" in text
    assert "Verified: List created" in text
    assert "Done — clean run" not in text  # humor off when failures present


def test_format_outcome_digest_clean_window_may_use_light_touch():
    text = format_outcome_digest(
        [{"status": "completed", "summary": "Sync finished", "verified": True}],
        allow_humor=True,
    )
    assert "Done — clean run" in text


def test_a_repeat_transcribed_slightly_differently_still_counts_as_a_repeat():
    # Reconnect re-asks are a second transcription of the same speech.
    history = [{'role': 'user', 'content': 'Please rewrite this welcome note: Welcome to the team, Alex.'}]
    for heard in ('please rewrite this welcome note welcome to the team alec',
                  'please rewrite the welcome note welcome to the team alex',
                  'Rewrite this welcome note: welcome to the team, Alex.'):
        assert 'provide the requested content in full' in repeated_request_prompt_section(heard, history), heard
    # A different request that shares words is not a repeat.
    # One-word changes of meaning are new requests, not repeats (Core review).
    base = [{'role': 'user', 'content': 'Show me the deals we won in the last 7 days'}]
    for changed in ('Show me the deals we won in the last 30 days',
                    'Show me the deals we lost in the last 7 days'):
        assert repeated_request_prompt_section(changed, base) == '', changed
    tickets = [{'role': 'user', 'content': 'List the open support tickets from March for Alex'}]
    for changed in ('List the closed support tickets from March for Alex',
                    'List the open support tickets from March for Sam',
                    'List the open support tickets from May for Alex'):
        assert repeated_request_prompt_section(changed, tickets) == '', changed
    for before, after in (
        ('Show me the paid invoices from this quarter', 'Show me the unpaid invoices from this quarter'),
        ('List the active accounts in the west region', 'List the inactive accounts in the west region'),
        ('Show the completed onboarding tasks for Alex', 'Show the incomplete onboarding tasks for Alex'),
        ('email the renewal reminder to the Acme contact', 'never email the renewal reminder to the Acme contact'),
        ('tell me which deals are closed in March', 'tell me which deals are not closed in March'),
        ('send the welcome sequence to new leads today', 'send the welcome sequence to all new leads today'),
        ('Summarize this account for the team', 'Summarize that account for the team'),
    ):
        assert repeated_request_prompt_section(after, [{'role': 'user', 'content': before}]) == '', after
    for other in ('Please send this welcome note to the team',
                  'please rewrite this goodbye note goodbye to the team alex now please',
                  'rewrite it'):
        assert repeated_request_prompt_section(other, history) == '', other
