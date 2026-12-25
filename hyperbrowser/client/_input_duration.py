from typing import Any, Mapping

# The session refuses an action it estimates at over 15 minutes. The estimate is
# an average, so an accepted one can take somewhat longer.
MAX_ACTION_SECONDS = 20 * 60
# The longest a smooth move takes when the caller doesn't set a duration.
MAX_AUTOMATIC_MOVE_SECONDS = 2
# More than the average pause after any character of smooth typing, typos
# included.
SMOOTH_CHARACTER_SECONDS = 0.6
# What sending one character costs on top of the caller's own delay.
CHARACTER_OVERHEAD_SECONDS = 0.05


def input_duration_seconds(payload: Mapping[str, Any]) -> float:
    """The most time human-like or delayed input adds to a computer action.

    The request must outlive it, or the client would give up while the input
    still runs. Returns 0 for an action without such options.
    """
    duration = 0.0
    if payload["action"] == "type_text":
        if payload.get("smooth"):
            duration = len(payload["text"]) * SMOOTH_CHARACTER_SECONDS
        elif payload.get("delayMs") is not None:
            duration = len(payload["text"]) * (
                payload["delayMs"] / 1000 + CHARACTER_OVERHEAD_SECONDS
            )
    elif payload.get("smooth"):
        moves = len(payload["path"]) if payload["action"] == "drag" else 1
        duration = (
            payload.get("durationMs", 0) / 1000 + moves * MAX_AUTOMATIC_MOVE_SECONDS
        )
    return min(duration, MAX_ACTION_SECONDS)
