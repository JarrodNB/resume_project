"""Read the visitor's pause and resume requests for the demo guide. Pure: no LiveKit, no model.

The bar's Pause button, or a click of the visitor's own on the app (taking over), calls `guide.pause`
`{reason}` on the agent; Resume calls `guide.resume` `{wandered}` (docs/architecture/demo-guide.md,
"Pause and take-over"). Both fields are fixed values checked here, so no page text comes through.
An empty payload means the defaults: a pause from the button, a resume on the page the tour left.
"""

import json

PAUSE = "guide.pause"
RESUME = "guide.resume"
PAUSE_REASONS = ("button", "took_over")


class ControlRefused(ValueError):
    """The payload is not one of the contract's pause or resume requests; the message is the browser's error text."""


def _object(raw: str, what: str) -> dict:
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        raise ControlRefused(f"The {what} request is not JSON.") from None
    if not isinstance(payload, dict):
        raise ControlRefused(f"The {what} request must be an object.")
    return payload


def read_pause(raw: str) -> str:
    """Why the visitor paused: "button" (the bar's Pause) or "took_over" (they clicked the app themselves)."""
    reason = _object(raw, "pause").get("reason", "button")
    if reason not in PAUSE_REASONS:
        raise ControlRefused("Unknown pause reason.")
    return reason


def read_resume(raw: str) -> bool:
    """Whether the visitor left the page the tour was on while it was paused."""
    wandered = _object(raw, "resume").get("wandered", False)
    if not isinstance(wandered, bool):
        raise ControlRefused("wandered must be true or false.")
    return wandered
