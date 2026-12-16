"""Synthetic history only; do not use as a replacement for registered acceptance."""
_HISTORICAL_PERIODS={2:"quarter",3:"week",4:"year"}

def historical_goal(slot):
    if type(slot) is not int or slot not in _HISTORICAL_PERIODS:
        raise ValueError("only synthetic historical cases use a period override")
    period=_HISTORICAL_PERIODS[slot]
    return {"statement":f"Increase opportunities next {period}","period":period,"metric":"opportunities_created"}
