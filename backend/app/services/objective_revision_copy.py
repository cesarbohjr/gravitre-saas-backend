"""Fixed descriptions of the saved comparison. No free-form evidence enters speech."""

FEWER_SAMPLES = (
    "The order changed. Too few eligible outcomes remained to rank the Plays by past results. "
    "The reason for the drop is unknown."
)
ENOUGH_SAMPLES = "The order changed. Enough eligible outcomes were available to use past results for ranking."
UNCHANGED_ORDER = "The review kept the same Play order."
UNKNOWN_REVISION = "The saved plan does not establish why it was revised."
SCHEDULED_REVIEW = "Scheduled review"

SPOKEN_EXPLANATIONS = frozenset({
    FEWER_SAMPLES, ENOUGH_SAMPLES, UNCHANGED_ORDER, UNKNOWN_REVISION, SCHEDULED_REVIEW,
})
