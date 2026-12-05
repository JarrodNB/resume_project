"""Fixed names and environment settings for the voice demo guide (ai-demo-guide).

The agent name must match the dispatch Rails puts in the demo guide's join token
(docs/architecture/demo-guide.md, "Phase 2 contract"). The guide speaks with the same realtime and
transcription models as live interviews (live_interviews/settings.py), because Rails prices its
heartbeat usage with the live interview bill's models, so they are not environment settings.
The Rails boundary uses the same service authentication as the live interview endpoints.
LiveKit itself reads LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET.
"""

from pydantic_settings import BaseSettings

from live_interviews.settings import REALTIME_MODEL, TRANSCRIPTION_MODEL

__all__ = ["AGENT_NAME", "REALTIME_MODEL", "TRANSCRIPTION_MODEL", "VISITOR_IDENTITY_PREFIX", "VOICE",
           "DemoGuideSettings"]

AGENT_NAME = "careerdrafter-demo-guide"
VOICE = "marin"
# The visitor's LiveKit identity is `demo-visitor-<user id>` (set by Rails in the join token).
VISITOR_IDENTITY_PREFIX = "demo-visitor-"


class DemoGuideSettings(BaseSettings):
    """The Rails boundary, read from the process environment."""

    interview_rails_origin: str = "http://api:3000"
    interview_service_secret: str = ""
