"""Read the browser's AI work updates for the demo guide. Pure: no LiveKit, no model.

The visitor's browser calls `guide.work_update` `{work, status}` on the agent when real AI work on
its screen changes (docs/architecture/demo-guide.md, "Work updates"). Both fields are fixed words,
checked here against the contract's lists, so no page text ever comes through. `WorkLog` keeps the
last status of each kind of work, so a repeated status is dropped instead of said twice.
"""

import json

WORK_UPDATE = "guide.work_update"

WORK_STATUSES = {
    "tailor_resume": ("started", "completed", "failed", "refused"),
    "interview": ("preparing", "ready", "active", "answered", "reviewed", "left", "failed", "refused"),
    "chat": ("answering", "answered", "failed", "refused"),  # a message sent from the chat page (the chat demo)
}


class WorkUpdateRefused(ValueError):
    """The payload is not one of the contract's work updates; the message is the browser's error text."""


def read_work_update(raw: str) -> tuple[str, str]:
    """`(work, status)` from the RPC payload, or WorkUpdateRefused. Other fields are ignored."""
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        raise WorkUpdateRefused("The work update is not JSON.") from None
    if not isinstance(payload, dict):
        raise WorkUpdateRefused("The work update must be an object.")
    work, status = payload.get("work"), payload.get("status")
    if not isinstance(work, str) or work not in WORK_STATUSES:
        raise WorkUpdateRefused("Unknown work.")
    if not isinstance(status, str) or status not in WORK_STATUSES[work]:
        raise WorkUpdateRefused(f"Unknown status for {work}.")
    return work, status


class WorkLog:
    """The last status the guide accepted for each kind of work."""

    def __init__(self):
        self._last: dict[str, str] = {}

    def record(self, work: str, status: str) -> bool:
        """Remember `status`; False when it repeats the last one for that work (nothing to say)."""
        if self._last.get(work) == status:
            return False
        self._last[work] = status
        return True

    def last(self, work: str) -> str | None:
        return self._last.get(work)
