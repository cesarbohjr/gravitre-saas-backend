"""Offline admission definitions retained from 9e23fe4d9d242ec3703c259594b7249c05d30a64."""
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Fact:
    source_ref: str
    text: str
    happened_at: datetime
    made_available_at: datetime
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class Case:
    case_id: str
    entity_key: str
    decision_at: datetime
    objective: str
    allowed_options: tuple[str, ...]
    facts: tuple[Fact, ...]


def _time_is_known(t: datetime) -> bool:
    return isinstance(t, datetime) and t.utcoffset() is not None
