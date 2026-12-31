"""Record numbers as people say them: "ticket ten forty two" is ticket 1042.

A wrong number would name the wrong record, so words are joined only where nothing else could be meant: one record is
named, the words make one number in one way, and the sentence ends there or goes on with a word that can't belong to an
amount. Everything else is left exactly as it was heard.
"""
from __future__ import annotations

import re

_DIGITS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine".split())} | {"oh": 0}
_TEENS = {w: n for n, w in enumerate("ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), 10)}
_TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_VALUES = {**_DIGITS, **_TEENS, **_TENS}
_WORD = "(?:" + "|".join(_VALUES) + ")"
_SCALE = "(?:hundred|thousand)"
_RUN = rf"{_WORD}(?:(?:[\s-]+{_SCALE})?(?:[\s-]+and)?[\s-]+{_WORD})*(?:[\s-]+{_SCALE})?\b"
_SAID_NUMBER = r"[\s,]+(?:number|no\.|id|#)"
_HESITATES = r"(?:(?:um+|uh+|erm?|hmm+)[\s,]+)*"  # Before the number only: in the middle ("ten, uh, forty two") it may be a new start.
# "Ticket" and "incident" name a record by themselves. The others are verbs or common words too ("order two monitors",
# "in case one of them", "the invoice twelve fifty"), so they need "number" after them.
_RECORD = rf"\b(?:(?:ticket|incident)(?:{_SAID_NUMBER})?|(?:case|request|invoice|order|issue|record|deal){_SAID_NUMBER})(?:\s+|[\s,]+(?=um|uh|er|hmm)){_HESITATES}"
_KNOWN = "INC|REQ|RITM|CHG|PRB|TKT"
_SPELLED = "|".join(r"[\s.-]+".join(prefix) for prefix in _KNOWN.split("|"))
_DASH = r"[\s-]+dash"
_PREFIX = rf"(?:\b(?:{_SPELLED})\.?(?:{_DASH})?[\s-]+|\b(?:[A-Z][\s.-]+){{1,5}}[A-Z]\.?{_DASH}\s+)"
# What may come next. A list of what may, not of what may not: any other word could be what the last number counts.
_GOES_ON = "please|is|isn't|was|wasn't|has|hasn't|and|or|with|for|to|from|as|because|but|if|so|then|now|today|again"
_CORRECTS = "no|not|sorry|actually|i mean|i meant|make that|rather|wait"
_ENDS = rf"(?=\s*$|\s*[,;:](?!\s*(?:{_WORD}|\d))|\s*[.!?)\"]|\s+(?:{_CORRECTS})\b|\s+(?:{_GOES_ON})\b(?![\s,]+(?:{_WORD}|\d)))"
_NAMES_A_RECORD = re.compile(
    rf"(?i)(?:\b(?:ticket|incident|case|request|invoice|order|issue|record|deal)s?(?:{_SAID_NUMBER}){{0,2}}(?:[\s,]*#?\d+[\s,.]+(?:{_CORRECTS}))?"
    rf"|\b(?:{_SPELLED})\.?(?:{_DASH})?|{_DASH})[\s,]+$"
)


def _number(run: str) -> str | None:
    """The digits a run stands for, or None if it can't be read one way only."""
    words = re.split(r"[\s-]+", run.lower())
    if len(words) == 1:  # "Ticket five" is clear as it is, and "the case one of them raised" isn't a number.
        return None
    if "hundred" in words or "thousand" in words:
        total = part = 0
        for before, word in zip(["", *words], words):
            if word == "and":
                continue
            if word == "thousand":
                if total or not part:
                    return None
                total, part = part * 1000, 0
            elif word == "hundred":
                if not 0 < part < 100:
                    return None
                part *= 100
            else:
                n = _VALUES[word]
                # After the first, a number only follows a scale word, or a unit its ten.
                if before and before not in {"hundred", "thousand", "and"} and not (before in _TENS and 0 < n < 10):
                    return None
                part += n
        return str(total + part)
    if "and" in words:  # "One and two" are two tickets.
        return None
    if all(word in _DIGITS for word in words):
        out = "".join(str(_DIGITS[word]) for word in words)
        # "One oh four, one oh four two" is somebody starting over, not one long number.
        again = any(out[cut:].startswith(out[: min(cut, 2)]) for cut in range(2, len(out) - 1)) and len(out) > 4
        return None if again or len(out) > 7 else out
    parts: list[str] = []
    for before, word in zip(["", *words], words):
        n = _VALUES[word]
        if before in _TENS and word in _DIGITS and n:
            parts[-1] = str(_TENS[before] + n)
        else:
            parts.append(str(n))
    # As people read a number out: "forty two", "one forty two", "ten forty two", "thirty oh one". Any more is two numbers.
    shape = "".join(str(len(part)) for part in parts)
    if shape in {"2", "12", "22"} or (shape == "211" and parts[1] == "0"):
        return "".join(parts)
    return None


def follows_a_record(before: str) -> bool:
    """Whether these words end by naming a record: a number after them is only joined here, never as a run of digits."""
    return bool(_NAMES_A_RECORD.search(before))


def spoken_record_numbers(text: str) -> str:
    def after(match: re.Match[str]) -> str:
        number = _number(match["run"])
        return match[0] if number is None else match["lead"] + number

    def spelled(match: re.Match[str]) -> str:
        number = _number(match["run"]) if match["run"] else match["digits"]
        if number is None or len(number) < 3:
            return match[0]
        letters = "".join(c for c in match["lead"] if c.isupper())
        return letters + ("-" if "dash" in match["lead"] else "") + number

    text = re.sub(rf"(?P<lead>{_PREFIX})(?:(?P<run>(?i:{_RUN}))|(?P<digits>\d{{3,}})\b)(?i:{_ENDS})", spelled, text)
    text = re.sub(rf"(?i)(?P<lead>{_RECORD})(?P<run>{_RUN}){_ENDS}", after, text)
    # Only right after a record's number: anywhere else "no, ten thirty" is a time.
    return re.sub(rf"(?i)(?P<lead>{_RECORD}#?\d{{2,}}(?:[\s,.]+(?:{_CORRECTS})){{1,2}}[\s,]+{_HESITATES}(?:ticket\s+)?)(?P<run>{_RUN}){_ENDS}", after, text)
