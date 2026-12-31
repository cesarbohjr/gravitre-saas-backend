"""Ticket numbers as people say them, through the same step Voice uses before anything is planned."""
from __future__ import annotations

import pytest

from app.services.voice_session_service import reconstitute_spoken_identity_fields


@pytest.mark.parametrize("heard,meant", [
    ("close ticket ten forty two", "close ticket 1042"),
    ("Close ticket ten forty-two, please.", "Close ticket 1042, please."),
    ("ticket number one oh four two", "ticket number 1042"),
    ("ticket one-oh-four-two", "ticket 1042"),
    ("ticket one thousand and forty two", "ticket 1042"),
    ("ticket one thousand forty two", "ticket 1042"),
    ("case number one hundred and five", "case number 105"),
    ("ticket twelve hundred", "ticket 1200"),
    ("order number twenty twenty six", "order number 2026"),
    ("ticket twenty three", "ticket 23"),
    ("ticket thirty oh one", "ticket 3001"),
    ("open I N C ten forty two", "open INC1042"),
    ("open I N C 1042", "open INC1042"),
    ("open O P S dash one two three", "open OPS-123"),
    ("close ticket ten forty two and tell Dana", "close ticket 1042 and tell Dana"),
    ("close ticket ten forty two please", "close ticket 1042 please"),
    ("close ticket ten forty two, please", "close ticket 1042, please"),
    ("call five five five one two three four", "call 5551234"),  # A run of digits elsewhere joins as before.
    ("set ticket one forty two to solved", "set ticket 142 to solved"),
    ("ticket seven seven oh two one five", "ticket 770215"),
    ("ticket ten forty two no ten forty three", "ticket 1042 no 1043"),
    # A correction right after.
    ("ticket ten forty two, no, ten forty three", "ticket 1042, no, 1043"),
    ("ticket 1042, I mean ten forty three", "ticket 1042, I mean 1043"),
    ("close ticket ten forty three, not ten forty two", "close ticket 1043, not 1042"),
    ("ticket one oh four two no wait one oh four three", "ticket 1042 no wait 1043"),
    ("ticket ten forty two, wait, no, uh, ten forty three", "ticket 1042, wait, no, uh, 1043"),
    # A pause for thought before the number.
    ("close ticket um ten forty two", "close ticket um 1042"),
    ("close ticket, uh, ten forty two, please", "close ticket, uh, 1042, please"),
])
def test_a_spoken_record_number_is_written_as_the_number(heard, meant):
    assert reconstitute_spoken_identity_fields(heard) == meant


@pytest.mark.parametrize("heard", [
    "call me at ten forty two",
    # Left as heard, so that it is asked about: which part was meant isn't clear.
    "close ticket ten, uh, forty two",
    "close ticket fifteen or fifty",
    "ticket fifty no fifteen",
    "ticket double four two",
    "close ticket ten forty two er ten forty three",
    "close this ticket, ten forty two people are waiting",
    "no, ten forty two works better",  # No record was named before.
    "ticket ten forty two days late",
    "raise it by twenty five percent",
    "tickets one and two",
    "ticket one thousand ten forty",  # Not one number.
    "tickets one hundred two hundred",
    "I want two or three of them",
    "add A B testing to the case",
    "do not close it",
    "ticket one and ticket two",
    "in case twenty two of them reply",
    "in order one two and six",
    "the issue one customer raised",
    # Another number, or what the last one counts, follows. Joined, these would name another record or amount.
    "close ticket ten forty two one more thing",
    "approve ticket ten forty two one question though",
    "assign ticket ten forty two one of ours is on it",
    "close ticket five one of them is a duplicate",
    "reopen tickets five six",
    "close tickets ten forty two ten forty three",
    "close ticket ten forty ten forty two",
    "close ticket one oh four one oh four two",
    "close ticket ten forty two ten forty three",
    "close ticket five ten and six",
    "close ticket ten forty and two more",
    "close ticket one oh four two one more thing",
    "tickets one two three",
    "close ticket five six, seven",
    "close ticket five six, seven and eight",
    "close ticket ten eleven, twelve",
    "close ticket ten forty, ten forty two",
    "close ticket 1042, no one oh four three one more thing",
    "close I N C one oh four two one more thing",
    "close ticket ID number one oh four two one more thing",
    "remind me about the case ten thirty",
    "charge the invoice twelve fifty",
    "split the order fifty fifty",
    "for the record twenty five is too many",
    "ticket ten forty two and ten forty three",
    "order two twenty four inch monitors",
    "order one twenty five foot cable",
    "order one two-liter bottle",
    "invoice five fifty to Acme",
    "in any case one two",
    "in that case one two",
    "deal fifty fifty",
    "Pay T J 500 dollars today",
    "Pay T J 500.",
    "Send the U S 2027 forecast",
    "I N C 500 dollars",
    "call me about ticket 1042, then at ten thirty",
])
def test_anything_else_is_left_as_it_was_heard(heard):
    assert reconstitute_spoken_identity_fields(heard) == heard
