"""Fixed names and environment settings for the voice demo guide (ai-demo-guide).

The agent name must match the dispatch Rails puts in the demo guide's join token
(docs/architecture/demo-guide.md, "Phase 2 contract"). The guide is a cascade of three OpenAI
models: a transcription model hears the visitor (the live interviews' batch model,
live_interviews/settings.py), a text model answers their questions, and a speech model reads every
line aloud in one voice. Rails bills only the models it knows (`Demo::GuideBill::MODELS`) and
refuses a heartbeat that names any other, so they are not environment settings. The Rails boundary
uses the same service authentication as the live interview endpoints. LiveKit itself reads
LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET.
"""

from pydantic_settings import BaseSettings

from live_interviews.settings import TRANSCRIPTION_MODEL

__all__ = ["AGENT_NAME", "ANSWER_MODEL", "SPEECH_MODEL", "TRANSCRIPTION_MODEL", "VISITOR_IDENTITY_PREFIX", "VOICE",
           "DemoGuideSettings"]

AGENT_NAME = "careerdrafter-demo-guide"
ANSWER_MODEL = "gpt-6-luna"  # answers the visitor's questions and calls the screen tools
SPEECH_MODEL = "gpt-4o-mini-tts"  # the spoken interview's speech model (interviews/audio_providers.py)
VOICE = "marin"
# The visitor's LiveKit identity is `demo-visitor-<user id>` (set by Rails in the join token).
VISITOR_IDENTITY_PREFIX = "demo-visitor-"


class DemoGuideSettings(BaseSettings):
    """The Rails boundary, read from the process environment."""

    interview_rails_origin: str = "http://api:3000"
    interview_service_secret: str = ""
