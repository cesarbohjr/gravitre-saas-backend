"""Hold back unsupported affirmative Goal claims (voice_goal_claim_gate_v1, #638).

A spoken turn's free-form answer can open with "Good news, you've hit your SLA
goal." before (or without) a governed Goal read. Nothing in a current-turn read
can back that claim: the read (``assistant_objective_progress``) reports
credited, pending and closed measurements and the independent measure, but no
"target met" verdict, and this module never infers one from a status or from
current versus target. So an affirmative Goal or credit claim in the model's own
words is withheld; the governed readback (voice_goal_readback.py) is the only
place Goal truth is said.

The gate works on whole sentences so the client transcript and speech see the
same text: answer text is released a sentence at a time, and a sentence that
makes such a claim is dropped from both, from the running answer an explain
aside reads, and from the persisted turn. A cut or stop drops whatever is held.
Negated, conditional, future and question sentences are not claims.
"""
from __future__ import annotations

import re

_NOUN = r"\b(?:goals?|targets?|objectives?|sla|slas|kpis?|quotas?|okrs?)\b"
_ACHIEVED = (
    r"\b(?:hit|hitting|met|meeting|meet|reached|reaching|achieved|achieving|exceeded|exceeding|"
    r"surpassed|surpassing|beat|beaten|beating|smashed|crushed|nailed|credited)\b"
)
_ON_TRACK = r"\bon track\b"
_NEGATED = r"\b(?:not|never|no longer|yet to|haven't|hasn't|hadn't|isn't|aren't|wasn't|weren't|didn't|don't|doesn't)\b|n't\b"
_NOT_YET_SO = (
    r"\b(?:if|whether|once|until|unless|could|would|might|may|will|won't|going to|need to|needs to|"
    r"want to|wants to|aim to|aims to|try to|trying to|to hit|to reach|to meet|to beat|to exceed|to achieve)\b"
)


# A negation or a not-yet word excuses a claim only from inside the claim's own
# clause, before the claim word ("haven't hit", "might reach"). One elsewhere in
# the sentence ("It isn't even close - you smashed the quota.") excuses nothing.
_CLAUSE_BREAK = re.compile(r"(;|:|,(?!\d)|\s[-–—]+\s|—|–|\s+(?:but|and|yet|so)\s+)")
_CONDITION_HEAD = re.compile(r"(?:if|whether|once|until|unless|when)\b")
_REPORTED_DOUBT = re.compile(r"\b(?:whether|if)\b")
# Turns of phrase that look like a negation or a condition but assert the claim.
_ASSERTIVE_IDIOM = re.compile(
    r"\bnot only\b|\bif you ask me\b|\bif i'm honest\b|\bif anything\b|"
    r"\b(?:you(?:'ll| will) be|i'm|i am|we're|we are) (?:glad|happy|pleased|delighted|thrilled|excited) "
    r"to (?:hear|know|say|report|share|announce|tell you)(?: that)?\b"
)
_CLAIM_WORD = re.compile(f"{_ON_TRACK}|{_ACHIEVED}")


def _segment_makes_claim(segment: str) -> bool:
    """One semicolon-free stretch: does any of its clauses assert the outcome?"""
    segment = segment.strip()
    if not segment or _CONDITION_HEAD.match(segment):
        # "Once you hit your target, I'll let you know." is a condition throughout.
        return False
    pieces = _CLAUSE_BREAK.split(segment)
    doubted = False
    for index in range(0, len(pieces), 2):
        clause = pieces[index]
        if index and "but" in pieces[index - 1]:
            # A contrast leaves the scope of an earlier "whether".
            doubted = False
        for claim in _CLAIM_WORD.finditer(clause):
            if doubted:
                continue
            if re.search(_NEGATED, clause[: claim.start()]):
                continue
            if re.search(_NOT_YET_SO, clause[: claim.end()]):
                continue
            return True
        if _REPORTED_DOUBT.search(clause):
            # "I can't confirm whether we finished on time and you hit your goal":
            # what follows shares the doubt.
            doubted = True
    return False


def is_unsupported_goal_claim(sentence: str) -> bool:
    """True for a sentence that affirms a Goal was met, credited or is on track."""
    text = " ".join(str(sentence or "").lower().replace("’", "'").split())
    if not text or "?" in text or not re.search(_NOUN, text):
        return False
    text = " ".join(_ASSERTIVE_IDIOM.sub(" ", text).split()).lstrip(" ,")
    return any(_segment_makes_claim(part) for part in text.split(";"))


def _sentence_end(text: str) -> int:
    """Index just past the first complete sentence in ``text``, or -1."""
    for i, ch in enumerate(text):
        if ch == "\n":
            return i + 1
        if ch in ".!?" and (i + 1 == len(text) or text[i + 1].isspace() or text[i + 1] in "\"')"):
            j = i + 1
            while j < len(text) and text[j] in "\"')":
                j += 1
            return j
    return -1


def without_goal_claims(text: str) -> str:
    """``text`` without any sentence that affirms a Goal was met, credited or on track.

    For text the gate never streamed: the brain's own completion summary, which
    is stored and handed to later turns as context. Text with no such sentence
    is returned unchanged.
    """
    rest = str(text or "")
    kept: list[str] = []
    dropped = False
    while rest:
        end = _sentence_end(rest)
        sentence, rest = (rest, "") if end < 0 else (rest[:end], rest[end:])
        if is_unsupported_goal_claim(sentence):
            dropped = True
        else:
            kept.append(sentence)
    return " ".join("".join(kept).split()) if dropped else str(text or "")


class GoalClaimGate:
    """Release answer text a sentence at a time, without unsupported Goal claims."""

    def __init__(self) -> None:
        self._buffer = ""
        self.dropped: list[str] = []

    def _release(self, sentence: str) -> str:
        if is_unsupported_goal_claim(sentence):
            self.dropped.append(sentence.strip())
            # Keep the spacing of what follows; the claim itself is gone.
            return " " if sentence[:1].isspace() else ""
        return sentence

    def feed(self, delta: str) -> str:
        """Add model text; return the text now safe to show and say ("" while a sentence is open)."""
        self._buffer += str(delta or "")
        out = []
        while True:
            end = _sentence_end(self._buffer)
            if end < 0:
                break
            sentence, self._buffer = self._buffer[:end], self._buffer[end:]
            out.append(self._release(sentence))
        return "".join(out)

    def flush(self) -> str:
        """The turn's text is complete: release (or drop) the open sentence."""
        rest, self._buffer = self._buffer, ""
        return self._release(rest) if rest.strip() else rest

    def discard(self) -> None:
        """A cut or stop: whatever is held is never shown or said."""
        self._buffer = ""

    def scrub(self, text: str) -> str:
        """``text`` (the turn's full content) without the sentences this gate dropped."""
        out = str(text or "")
        for sentence in self.dropped:
            if sentence:
                out = out.replace(sentence, "")
        return " ".join(out.split()) if self.dropped else out
