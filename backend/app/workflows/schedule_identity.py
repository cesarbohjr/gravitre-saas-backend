"""Stable identity for a governed schedule fire, independent of worker or retries."""
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5


def schedule_window_key(schedule_id: str, fire_at: str) -> str:
    dt = datetime.fromisoformat(fire_at.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('Schedule window must have a timezone')
    return f'{schedule_id}:{dt.astimezone(timezone.utc).isoformat()}'


def scheduled_run_id(org_id: str, environment: str, schedule_id: str, window: str) -> str:
    prefix = f'{schedule_id}:'
    if not isinstance(window, str) or not window.startswith(prefix):
        raise ValueError('Schedule window does not belong to schedule')
    canonical = schedule_window_key(schedule_id, window[len(prefix):])
    return str(uuid5(NAMESPACE_URL, f'gravitre:scheduled-run:v1:{org_id}:{environment}:{canonical}'))
