"""What the search box reads as an exact rule, and what stays plain words."""
import pytest

from app.rag.search_terms import Asked, Rule, asked_for


@pytest.mark.parametrize(("typed", "text", "rules"), [
    ("refund policy", "refund policy", []),
    ('"net  30" terms', "net 30 terms", [("text", "net 30", True)]),
    ("“net 30” terms", "net 30 terms", [("text", "net 30", True)]),
    ("refund -draft", "refund", [("text", "draft", False)]),
    ('refund -"old plan"', "refund", [("text", "old plan", False)]),
    ("title:handbook leave", "handbook leave", [("title", "handbook", True)]),
    ('Title:"staff handbook" -title:draft', "staff handbook", [("title", "staff handbook", True), ("title", "draft", False)]),
    ("source:notion refund -source:hubspot", "refund", [("source", "notion", True), ("source", "hubspot", False)]),
    ("state-of-the-art follow-up", "state-of-the-art follow-up", []),
    ("profit - loss", "profit loss", []),
    ("note: call", "note: call", []),
    ('the "unfinished', "the unfinished", []),
    ("-draft", "", [("text", "draft", False)]),
])
def test_what_is_a_rule(typed, text, rules):
    assert asked_for(typed) == Asked(text, tuple(Rule(*rule) for rule in rules))


@pytest.mark.parametrize(("value", "text", "fits"), [
    ("net 30", "Terms: NET\n30.", True), ("net 30", "net 300", False), ("net 30", "planet 30", False), ("acme", "see acme.com", True),
    ("to be", "has to be said", True), ("a.b", "axb", False), ("c++", "in C++ only", True), ("café", "the Café.", True), ("50%", "50% off", True),
])
def test_a_phrase_is_whole_words_in_any_case_and_nothing_in_it_is_a_pattern(value, text, fits):
    assert Rule("text", value).fits(text) is fits


def test_what_follows_a_closing_quote_is_kept_and_starts_no_rule():
    asked = asked_for('"net 30"-day terms "refund policy"(draft)')
    assert [(r.value, r.wanted) for r in asked.rules] == [("net 30", True), ("refund policy", True)]
    assert "day" in asked.text and "(draft)" in asked.text
