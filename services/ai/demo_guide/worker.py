"""Start the `ai-demo-guide` LiveKit Agents worker: the voice guide for demo accounts.

Run with `python -m livekit.agents start demo_guide/worker.py`. The worker connects out to LiveKit
(LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET) and registers for explicit dispatch under the
agent name Rails puts in each demo guide join token; it serves no HTTP. Each job calls Rails over
the internal boundary (INTERVIEW_RAILS_ORIGIN, INTERVIEW_SERVICE_SECRET) and talks to OpenAI with
OPENAI_API_KEY: a transcription model, a text model and a speech model (demo_guide/settings.py). It
reads no database: what is on screen comes from the visitor's browser.
Tracing uses the live interviews' Logfire setup, which keeps everything said (exported only when LOGFIRE_TOKEN is
set): each job is one trace with its cost, flushed when the job shuts down.

Demo traffic is small (links on resumes), so the worker keeps no warm job process: a tour starts a
process on demand, which adds a few seconds before the guide first speaks but saves memory on the
shared server. On SIGTERM the worker drains: it takes no new tours and exits once its running ones
end, or after DRAIN_SECONDS. Deploys start the new worker before draining the old one
(infra/compose/restart-changed-services.sh).
"""

import asyncio

from livekit.agents import AgentServer, AgentSession, JobContext, JobProcess
from livekit.plugins import openai

from demo_guide.agent import GUIDE_LANGUAGE, guide_session_options, run_demo_guide
from demo_guide.client import RailsDemoGuideClient
from demo_guide.settings import (
    AGENT_NAME,
    ANSWER_MODEL,
    SPEECH_MODEL,
    TRANSCRIPTION_MODEL,
    VOICE,
    DemoGuideSettings,
)
from live_interviews.agent import live_vad
from live_interviews.telemetry import configure_live_tracing
from telemetry.tracing import flush_tracing


def prewarm(proc: JobProcess) -> None:
    """Set up tracing and the voice activity detector before the tour starts (see live_interviews/worker.py)."""
    configure_live_tracing()
    proc.userdata["vad"] = live_vad()


async def entrypoint(ctx: JobContext) -> None:
    configure_live_tracing()  # already done by prewarm; a no-op then
    settings = DemoGuideSettings()

    def make_session() -> AgentSession:
        vad = ctx.proc.userdata.get("vad") or live_vad()
        return AgentSession(stt=guide_transcriber(), llm=guide_answer_model(), tts=guide_voice(),
                            **guide_session_options(vad))

    await run_demo_guide(
        ctx,
        rails=RailsDemoGuideClient(settings.interview_rails_origin, settings.interview_service_secret),
        make_session=make_session,
    )

    async def flush() -> None:
        await asyncio.to_thread(flush_tracing)

    ctx.add_shutdown_callback(flush)


# A tour is at most 15 counted minutes and the agent's own wall-clock cap is 25 minutes
# (WALL_CLOCK_SECONDS in demo_guide/agent.py); the extra 5 minutes let it say goodbye and finish.
def guide_transcriber() -> openai.STT:
    """Hears the visitor: the batch model transcribes each turn once the voice detector says it ended."""
    return openai.STT(model=TRANSCRIPTION_MODEL, language=GUIDE_LANGUAGE, use_realtime=False)


def guide_answer_model() -> openai.responses.LLM:
    """Answers the visitor and calls the screen tools. Low reasoning keeps replies quick; the request
    settings fix cache writes at the 30-minute lifetime its price assumes (llm/model_prices.py)."""
    return openai.responses.LLM(model=ANSWER_MODEL, use_websocket=False, reasoning={"effort": "low"},
                                service_tier="default", prompt_cache_options={"mode": "implicit", "ttl": "30m"})


def guide_voice() -> openai.TTS:
    """Reads every line aloud, in one voice."""
    return openai.TTS(model=SPEECH_MODEL, voice=VOICE,
                      instructions="Speak warmly and clearly at a relaxed pace, like a friendly guide showing "
                                   "someone around an app.")


DRAIN_SECONDS = 30 * 60
IDLE_PROCESSES = 0

server = AgentServer(drain_timeout=DRAIN_SECONDS, num_idle_processes=IDLE_PROCESSES, setup_fnc=prewarm)
server.rtc_session(entrypoint, agent_name=AGENT_NAME)
