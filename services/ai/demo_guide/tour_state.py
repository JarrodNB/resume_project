"""Keep the demo guide's place in the tour. Pure: no LiveKit, no Rails, no model.

The stops run in a fixed order and only forward: the guide moves to the next stop, or skips ahead
when the visitor asks. Going back to a page is still possible with `go_to`; the tour's place does
not move back. A refused move raises StopRefused with a plain sentence the model can act on.
"""

from dataclasses import dataclass

STOPS = ("welcome", "library", "saved_job", "job_resume", "interview_prep", "wrap_up")


class StopRefused(ValueError):
    """The move is not allowed; the message says what to do instead, in plain words."""


@dataclass
class TourState:
    position: int = 0

    @property
    def stop(self) -> str:
        return STOPS[self.position]

    @property
    def at_last_stop(self) -> bool:
        return self.position == len(STOPS) - 1

    def advance(self, to: str | None = None) -> str:
        """Move to the next stop, or forward to `to`; returns the new stop."""
        if to is None or to == "":
            if self.at_last_stop:
                raise StopRefused("This is already the last stop. When the visitor is done, call end_tour.")
            self.position += 1
            return self.stop
        if to not in STOPS:
            raise StopRefused(f"There is no tour stop called {to}. The stops are " + ", ".join(STOPS) + ".")
        target = STOPS.index(to)
        if target == self.position:
            raise StopRefused(f"The tour is already at {to}; carry on with it.")
        if target < self.position:
            raise StopRefused(f"The tour is already past {to}. You can still open any page with go_to and talk "
                              "about it, without changing the tour stop.")
        self.position = target
        return self.stop
