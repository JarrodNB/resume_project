"""Fixed names and environment settings for the live interview agent (ai-live).

The agent name must match Rails (`Interviews::JoinLiveService::AGENT_NAME`), because Rails'
join token asks LiveKit to dispatch exactly that agent. The realtime, transcription and turn
decider models are fixed too: Rails bills only these three, plus the earlier transcription model
for workers still on older code (`Interviews::LiveConversationBill::MODELS`), and refuses a
heartbeat that names any other model, so they are not environment settings. Each
persona always speaks with the same voice. LiveKit itself reads LIVEKIT_URL, LIVEKIT_API_KEY
and LIVEKIT_API_SECRET.
"""

from pydantic_settings import BaseSettings

AGENT_NAME = "careerdrafter-live-interviewer"

# The realtime speech model, and the model that transcribes what the candidate says (for their
# captions and saved answers). Changing either needs Rails' bill (and the realtime model's
# reservation) updated too.
REALTIME_MODEL = "gpt-realtime-2.1-mini"
# The cheaper batch transcription model (the turn-based interview's captions use it too,
# interviews/live_transcription.py): it costs about a quarter as much as the streaming model, but
# sends each committed chunk of speech as one finished transcript instead of word by word.
TRANSCRIPTION_MODEL = "gpt-transcribe"
TRANSCRIPTION_MICRODOLLARS_PER_MINUTE = 4_500  # US$0.0045 per minute of audio (75 per second)

# The small text model that judges what each candidate turn meant (agents/live_turn_decider_agent.py).
# The candidate waits in silence while it decides, so it gets minimal thinking and a short limit;
# past the limit the controller falls back to a safe step.
DECIDER_MODEL = "gpt-6-luna"
DECIDER_THINKING = "minimal"
DECIDE_TIMEOUT_SECONDS = 4.0

# One OpenAI realtime voice per interviewer persona.
PERSONA_VOICES = {"maya": "marin", "daniel": "cedar", "priya": "shimmer"}


class LiveInterviewSettings(BaseSettings):
    """The Rails boundary, read from the process environment."""

    interview_rails_origin: str = "http://api:3000"
    interview_service_secret: str = ""
