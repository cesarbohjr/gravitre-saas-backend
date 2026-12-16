"""Comparable won rate and average amount over complete verified CRM reads."""
from datetime import timedelta
from decimal import Decimal, DecimalException
from hashlib import sha256
import json
import re
from typing import NamedTuple

from app.services.objective_comparable_windows import Slice, compare_windows
from app.services.objective_observed_baseline import _day

class ClosedRecordShape(NamedTuple):
    state: str
    closed_on: str
    amount: str
    currency: str
    won: str
    lost: str
    open: str

def compare_closed_records(observed, *, complete, scope, system, connector, record_type, as_of, shape, days):
    if (complete is not True or not observed or not all((scope, system, connector, record_type))
            or type(days) is not int or not 1 <= days <= 366):
        return {}
    split = as_of - timedelta(days=days)
    start = split - timedelta(days=days)
    wins, closed = [0, 0], [0, 0]
    money = [Decimal(0), Decimal(0)]
    units, seen, proofs = set(), set(), [[], []]
    money_known = True
    for row in observed:
        if not isinstance(row, dict):
            return {}
        key, ev = row.get("record"), row.get("evidence")
        if (not isinstance(key,str) or not key or key in seen or row.get("connector") != connector
                or not isinstance(ev, dict) or ev.get("record_id") != key
                or ev.get("system") != system or ev.get("record_type") != record_type):
            return {}
        seen.add(key)
        stage = ev.get(shape.state)
        if stage == shape.open:
            continue
        if stage not in (shape.won, shape.lost):
            return {}
        day = _day(ev.get(shape.closed_on))
        if day is None or day > as_of:
            return {}
        if not start <= day < as_of:
            continue
        slot = int(day >= split)
        closed[slot] += 1
        wins[slot] += int(stage == shape.won)
        proofs[slot].append(sha256(json.dumps([scope,connector,key,day.isoformat(),stage]).encode()).hexdigest())
        unit = ev.get(shape.currency)
        try:
            value = Decimal(str(ev.get(shape.amount)))
        except DecimalException:
            money_known = False
            continue
        if (not value.is_finite() or not 0 <= value <= Decimal("1000000000000000")
                or not isinstance(unit,str) or re.fullmatch("[A-Z]{3}",unit) is None):
            money_known = False
            continue
        units.add(unit)
        money[slot] += value

    def measure(metric, method, unit, numerator):
        def observed_slice(i, begin, end):
            return Slice(system,scope,metric,method,unit,begin,end,True,Decimal(numerator[i]),
                         Decimal(closed[i]),tuple(proofs[i]))
        first, last = observed_slice(0,start,split), observed_slice(1,split,as_of)
        diff = compare_windows(first, last)
        if diff.get("status") != "observed":
            return None
        labels = ("earlier","later")
        windows = {label: {"start": win.start.isoformat(), "endExclusive": win.end_exclusive.isoformat(),
                          "numerator": str(numerator[i]), "denominator": closed[i], "value": diff[label]}
                   for i, (label, win) in enumerate(zip(labels, (first,last), strict=True))}
        return {"metricKey":metric,"method":method,"unit":unit,"direction":diff["direction"],**windows}
    rate = measure("win_rate_pct","closed_won_divided_by_all_closed","percent",[v*100 for v in wins])
    mean = measure("avg_closed_deal_amount","mean_amount_of_all_closed",next(iter(units)),money) if (
        money_known and len(units)==1) else None
    return {row["metricKey"]: row for row in (rate,mean) if row is not None}
