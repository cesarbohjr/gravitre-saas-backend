def rival_state(steps, selected_key):
    keys=[s.get('playKey') for s in steps]
    if len(keys)!=len(set(keys)) or selected_key not in keys:
        return 'missing_or_ambiguous_selection'
    selected=steps[keys.index(selected_key)]
    def eligible(step):
        return step.get('status')=='ready' and step.get('movesPrimary') is True
    if not eligible(selected):
        return 'selected_not_ready_primary'
    others=[s for s in steps if s.get('playKey')!=selected_key and eligible(s)]
    if not others:
        return 'no_equal_ready_primary_rival'
    if keys[0]==selected_key:
        return 'already_first'
    if not eligible(steps[0]):
        return 'first_not_equal_tier'
    return 'equal_tier_rival_ranked_ahead'
