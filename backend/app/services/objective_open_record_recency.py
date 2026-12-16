"""Verified dormant open records from sealed planning observations, not list rows."""
from datetime import timedelta
from decimal import Decimal, DecimalException
import re

from app.services.objective_observed_baseline import _day


def verified_open_record_recency(
    observed, *, complete, system, connector, record_type, as_of, idle_days,
):
    if (complete is not True or not observed or not all((system,connector,record_type))
            or type(idle_days) is not int or not 1 <= idle_days <= 366):
        return None
    cutoff = as_of - timedelta(days=idle_days)
    seen, dated, dormant, undated = set(), 0, [], 0
    total, units, money_known = Decimal(0), set(), True
    for row in observed:
        if not isinstance(row,dict):
            return None
        key, e = row.get("record"), row.get("evidence")
        if (not isinstance(key,str) or not key or key in seen or row.get("connector")!=connector
                or not isinstance(e,dict) or e.get("record_id")!=key or e.get("system")!=system
                or e.get("record_type")!=record_type):
            return None
        seen.add(key)
        stage=e.get("stage_outcome")
        if stage in ("lost","won") and e.get("closed_status_verified") is True:
            continue
        if stage!="open" or e.get("closed_status_verified") is not False:
            return None
        activity=_day(e.get("last_activity_at"))
        if activity is None or activity > as_of:
            undated+=1
            continue
        dated+=1
        if activity>cutoff:
            continue
        dormant.append(key)
        unit=e.get("currency")
        try:
            amount=Decimal(str(e.get("amount")))
        except DecimalException:
            money_known=False
            continue
        if (not amount.is_finite() or not 0<=amount<=Decimal("1000000000000000")
                or not isinstance(unit,str) or not re.fullmatch("[A-Z]{3}",unit)):
            money_known=False
            continue
        units.add(unit)
        total+=amount
    # Report an unknown population instead of treating incomplete dates as recent activity.
    if undated or not dated:
        return None
    money = ({"status":"verified","currency":next(iter(units)),"value":str(total)}
             if dormant and money_known and len(units)==1 else {"status":"unknown"})
    return {"method":"verified_open_record_last_activity","daysWithoutActivity":idle_days,
            "asOf":as_of.isoformat(),"openRecords":dated,"quietRecords":len(dormant),
            "citedRecordIds":sorted(dormant)[:10],"amount":money}
