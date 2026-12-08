"""Illustrative screening for fictional 800 m athletes."""

MAX_AGE = 20
MAX_PB_SECONDS = 110


def valid_age(value):
    """Age is expressed in whole, positive years."""
    return type(value) is int and value > 0


def valid_pb(value):
    """A positive time in seconds, including fractional seconds."""
    return type(value) in (int, float) and 0 < value < float("inf")


def evaluate_athlete(age=None, pb_seconds=None):
    """Apply strict cutoffs to synthetic data and report input issues by field."""
    missing = []
    invalid = []
    for field, value, validator in (
        ("age", age, valid_age),
        ("pb_seconds", pb_seconds, valid_pb),
    ):
        if value is None:
            missing.append(field)
        elif not validator(value):
            invalid.append(field)

    if invalid:
        status = "invalid_input"
    elif missing:
        status = "missing_information"
    elif age < MAX_AGE and pb_seconds < MAX_PB_SECONDS:
        status = "meets_illustrative_thresholds"
    else:
        status = "does_not_meet_illustrative_thresholds"

    return {"status": status, "missing_fields": missing, "invalid_fields": invalid}
