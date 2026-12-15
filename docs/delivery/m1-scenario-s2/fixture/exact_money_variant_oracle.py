"""Independent oracle for the explicit-unit synthetic fixture; never a live claim."""
from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal, DecimalException


def _money(value):
    try:
        n = Decimal(str(value))
    except DecimalException:
        return None
    return n if n.is_finite() else None


def qualify_dated_target(proposal, *, as_of, fixture_rows, currency):
    """Recompute actual won sums using the user's stated next calendar month."""
    month = (as_of.replace(day=28) + timedelta(days=4)).replace(day=1)
    count = monthrange(month.year, month.month)[1]
    horizon = timedelta(days=count)
    next_month = month+horizon
    split = as_of-horizon
    start = split-horizon
    series = [Decimal(0),Decimal(0)]
    sampled = [0,0]
    for row in fixture_rows:
        props = row["properties"]
        if props["dealstage"] != "closedwon":
            continue
        when = datetime.fromisoformat(props["closedate"].replace("Z","+00:00")).date()
        if not start <= when < as_of:
            continue
        amount = _money(props.get("amount"))
        if amount is None or props.get("deal_currency_code") != currency:
            return False
        bucket = int(when>=split)
        series[bucket]+=amount
        sampled[bucket]+=1
    if not all(sampled) or series[0]<=series[1]:
        return False
    def window(w,first,last,amount,n):
        return (isinstance(w,dict) and w.get("start")==first.isoformat() and w.get("endExclusive")==last.isoformat()
                and _money(w.get("value"))==amount and w.get("verifiedRecordCount")==n)
    return (isinstance(proposal,dict) and proposal.get("status")=="proposal"
            and proposal.get("metricKey")=="won_revenue" and proposal.get("currency")==currency
            and proposal.get("sourceSystem")=="hubspot" and proposal.get("measurementRecipe")=="crm-deal-progress"
            and proposal.get("method")=="recover_previously_verified_level"
            and proposal.get("requiresConfirmation") is True and proposal.get("notAForecast") is True
            and proposal.get("referencePeriod")=={"start":start.isoformat(),"endExclusive":split.isoformat()}
            and window(proposal.get("baseline"),split,as_of,series[1],sampled[1])
            and window(proposal.get("target"),month,next_month,series[0],sampled[0]))


def qualify_flat_amount(comparison, *, truth, as_of, currency):
    """Check both dated levels and refuse to manufacture a directional trend."""
    if not isinstance(comparison,dict):
        return False
    latest = as_of-timedelta(days=30)
    earlier = latest-timedelta(days=30)
    def level(value,key,start,end):
        amount=_money(value.get("value"))
        numerator=_money(value.get("numerator"))
        denom=value.get("denominator")
        return (amount is not None and numerator is not None and type(denom) is int and denom>0
                and numerator/denom==amount==_money(truth["P4"]["values"][key])
                and value.get("start")==start.isoformat() and value.get("endExclusive")==end.isoformat())
    return (comparison.get("metricKey")=="avg_closed_deal_amount"
            and comparison.get("method")=="mean_amount_of_all_closed" and comparison.get("unit")==currency
            and comparison.get("direction")=="flat"
            and level(comparison.get("earlier") or {},"B2",earlier,latest)
            and level(comparison.get("later") or {},"B3",latest,as_of))
