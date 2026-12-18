# AGENTS.md — services/ai

## Purpose

All LLM work: resume parsing, job URL scraping and pasted job ads into structured profiles, gap analysis,
resume tailoring, interview questions and answer coaching, and long-term user memory. Traced in Logfire.

## Stack

Python SQS workers (ElasticMQ locally), boto3, Pydantic, Pydantic AI
(agents, tools, structured outputs) on OpenAI models, Pydantic Evals, Logfire, pgvector for memory
retrieval. Existing queue workers use exec health probes. The shared FastAPI app starts at
`app.py` and runs integrated interview execution using explicitly configured providers.
Its lifespan supervises directly dispatched Rails claims; Rails jobs own retry/recovery
and cleanup. Private audio helpers validate sealed
capabilities and decode audio offline. `interviews/fixture_app.py` is isolated offline
test support. See docs/architecture/interview-sessions.md.

## Local Rules

- `execution/runner.py` is the shared bounded execution/lease supervisor. Feature
  adapters own claims, provider calls and Rails acceptance. Its optional output sink
  does not create a second scheduling or accounting lifecycle. `/internal/executions`
  receipts acknowledge a nudge only; Rails owns durable delivery and watchdog jobs.
- Streaming is an opt-in output sink on that runner, never another lifecycle.
  Interviews opt into the answer-turn output sink (`interviews/spoken_stream.py`). Real coaching
  turns consume the model stream and publish lifecycle status, but withhold provisional spoken
  text until the owner chooses Continue. Candidate transcription and LiveKit stay separate.
  `execution/stream_runtime.py` creates no Redis client
  when only final-only adapters are registered; observer sockets never start work.
  See docs/architecture/ai-streaming.md for capability, replay and latency contracts.

- Workers consume task messages from SQS and publish results to the `ai_results` queue.
  Basic Interview is the scoped exception: a separate FastAPI process claims durable
  operations and returns results through authenticated internal Rails HTTP. Rails still
  owns every domain write; existing queued features keep their transport and behavior.
  See docs/architecture/interview-sessions.md for the boundary and staged implementation.
  The database connection uses the read-only `ai_reader` role (career library and jobs for gap
  analysis; career library embeddings for memory retrieval); never attempt writes. Rails writes
  the embeddings; the worker embeds search queries. Private queries are scoped by the task
  message's `user_id`.
  SQL lives only in `database/`. Rails grants the role its tables
  (`lib/ai_reader_access.rb`); a new table needs a grant there. Queued-task uploaded files are read (never written) from the S3 uploads bucket by
  their Active Storage blob key.
- Interview audio uses Rails-issued capabilities through a separate client with no application
  credentials. Validate exact storage origins, checksum/size and fully decoded duration before
  provider calls; never rewrite signed URLs or use bucket credentials for interview audio.
- Receive one message at a time, and delete it only after its result is published. Task
  handlers must be safe to run twice, because SQS can redeliver.
- The separate fake interview runtime intentionally disables real provider requests and
  remote telemetry, even if unrelated provider credentials exist in its environment. Its
  injected fake classifiers still exercise shared screening and guardrails.
- **All dialogue/reasoning LLM work uses Pydantic AI agents.** Never call the OpenAI SDK directly.
  The approved spoken-interview audio exception uses bounded HTTP adapters only for
  transcription and exact saved-text speech, behind Rails-owned per-dispatch accounting.
  It does not perform dialogue reasoning. See docs/architecture/interview-provider-accounting.md.
  - One agent per file (`agents/gap_analysis_agent.py`), with a Pydantic model as its `output_type`.
  - Keep related tools together in their domain and register them on the agents that need them.
  - Workers inject per-task context (user ID, retrieved memories) through the agent's `deps`.
- Instructions/system prompts live in their own files (`prompts/`), one per file, with descriptions of non-obvious inputs/outputs.
- Use Pydantic models for every queue message and every structured LLM output.
- **Logfire tracing** comes from Pydantic AI's OpenTelemetry instrumentation
  (`Agent.instrument_all()` at worker startup). Tag traces with the user ID and task ID,
  and flush at the end of each task. Known name, contact email, and phone are placeholders
  on the trace and on the provider request. Resume imports also detect names, emails,
  and phones locally with `pii/` before screening; structured output is restored before
  source checks. Detection is probabilistic, especially for unfamiliar names. Keep task
  privacy active through parent span completion and exception logging. Remote export is enabled only when
  `LOGFIRE_TOKEN` is set in `services/ai/.env` (copied from `.env.example`, never committed).
  `LOGFIRE_ENVIRONMENT` labels environments; export does not prompt for login.
- **Human-in-the-loop uses Pydantic AI deferred tools.** When an agent needs information
  from the user, it calls an external `ask_user` tool and the run ends with
  `DeferredToolRequests`. The worker publishes a `needs_user_input` result containing the
  question(s) and only newly generated provider fragments. When the user answers, Python
  reads the owned task chain and canonical commands to rebuild `DeferredToolResults`. Career-library editing implements
  this with distinct linked tasks per turn; browser input never supplies saved agent history.
  Its handler restores exact coverage for previous checked/generated messages and screens
  only new feedback/answers. Completed career-library section reviews are a scoped
  exception: they return independent optional enrichment questions with their assessments,
  without pausing a section-wide agent. Answers start separate individual regeneration
  tasks, rather than resuming review history. Gap analysis doesn't ask questions.
  Tailoring generates one complete draft per queued execution and does not use `ask_user`.
- **User-written text is screened for prompt injection before it enters a prompt** (`screening/`),
  including an uploaded resume before it is parsed; a blocked resume fails the import.
  Every generative agent declares an official Harness `InputGuardrail` through `capabilities`,
  and trusted builders bind exact assembled prompts to approved sources. Spoken preparation career/job context and answer
  turns are an explicit user-authorized exception: no injection classifier runs; manual
  avoided-question preferences still require an existing approval or operation-billed screening; exact
  input integrity, context limits, contact replacement and accounting remain. A missing
  `TYPESAFE_API_KEY` prevents Jev calls. Job study-guide generation is a scoped exception:
  it reads bounded current owned job text without injection classification or source approvals.
  Read `screening/AGENTS.md` before changing what
  enters any prompt: it owns the rules, persisted approvals and scoped exceptions
  (scraped ads, chat, spoken interviews).
- **Every agent has evals** in `evals/`, written with Pydantic Evals:
  - Basic Interview preparation and spoken dialogue are an explicitly scoped first-iteration
    exception: automated quality datasets, evaluators and LLM judges remain deferred.
    Verify contracts offline and use bounded representative provider smoke checks; do not
    report deterministic tests as evidence of interview quality.
  - One dataset file per agent (`evals/datasets/tailoring_cases.yaml`) and one runner per
    agent (`evals/run_tailoring_evals.py`).
  - Use deterministic evaluators where possible; use LLM-as-judge only for subjective
    checks (relevance, question quality, faithfulness).
  - Test data is synthetic or anonymized. Never commit real user resumes.
  - Report results to Logfire. Run evals after any prompt, model, or agent change:
    `docker compose run --rm ai-worker python -m evals.run_tailoring_evals` (Jev screen:
    `docker compose run --rm ai-worker python -m evals.run_user_text_screen_evals`).
    Interview agents: `docker compose run --rm ai-worker python -m evals.run_interview_questions_evals`
    and `docker compose run --rm ai-worker python -m evals.run_interview_feedback_evals`.

## Documentation

Use docstrings for public interfaces, LLM tools, and non-obvious behavior or side effects.
Tool descriptions and model field descriptions are model-facing contracts: keep them precise.
Use a short plain-English module docstring following the root file-header guidance;
explain the job and important limits. Tiny, self-explanatory files and generated code can
skip it. Export indexes are not required.

## Contents

- `conversation_logging/` — local-only readable Markdown exchanges grouped by user and
  individual AI task, with redeliveries appended to that task file; concrete requests are captured after masking.

- `app.py` — shared FastAPI startup and interactive AI HTTP service composition
- `worker/` — queue polling, envelopes, task dispatch/handlers, SQS/S3 clients and task-only
  profile/tracing adapters (see `worker/AGENTS.md`)
- `settings.py` — `AISettings` for reusable model, screening, limits and read-only retrieval
  options; `worker/settings.py` extends it with queue/storage delivery settings
- `llm/` — generative model selection, the shared agent run (`run_generative_agent.py`),
  per-request usage accounting, pricing and run limits
- `privacy/` — explicit known-contact/import masking for model input, output and embeddings
- `telemetry/` — process-independent Logfire instrumentation, privacy processors, prompt
  labels and bounded export flushing
- `agents/` — Pydantic AI agents (`resume_parsing_agent.py`, `parse_job_posting_agent.py`,
  `gap_analysis_agent.py`, `user_text_screen_agent.py`, `resume_tailoring_agent.py`,
  `interview_questions_agent.py`, `interview_feedback_agent.py`)
- `prompts/` — agent instructions
- `model_inputs/` — deterministic workflow-specific user-text rendering from selected, screened sources
- `schemas/` — structured output models (`ParsedResume`, `ParsedJobPosting`, `ScrapedJobPosting`,
  `GapAnalysis`), the gap analysis input (`GapAnalysisContext`), and
  `LibrarySearchMatch` (a similarity search hit)
- `database/` — read-only Postgres access (`ai_reader`): the job and career library for gap
  analysis, and similarity search over `library_embeddings`
- `memory/` — embeds search queries (Pydantic AI `Embedder`) and fuses cosine order with BM25
- `gap_analysis/` — gap analysis prompt building (short labels), output checks, copying
  evidence text from the library, and required whole-library preparation before generation
- `text_limits.py` — character caps checked before Jev and generative runs (the same numbers
  Rails stores in `TextLimits`)
- `screening/` — Jev yes/no screen for user-written text, plus a short phrase check for
  obvious instruction overrides. A string over the screen cap is rejected before the call
  (`too_long`)
- `tailoring/` — section order, labeled sources, the section prompt, output-shape
  and label checks, and turning the agent's draft into resume section JSON
- `documents/` — PDF/DOCX text extraction
- `pii/` — local import contact detection, opaque task-local replacements, and restoration;
  bundled Presidio/spaCy assets, coverage limits, and licenses are documented in its README
- `scrapers/` — pinned public HTML fetching and page selection, with a LinkedIn guest adapter;
  no LLM or script execution in acquisition
- `job_postings/` — selected scraped HTML to readable ad text, shared source validation,
  and structured pasted/scraped postings; the shared ad parser handles prose and lists
- `evals/` — Pydantic Evals datasets, evaluators, and runners
- `tests/` — pytest suite (`docker compose run --rm ai-worker pytest`)
- `pyproject.toml` / `uv.lock` — dependencies, managed with `uv`
  (add one with `docker compose run --rm ai-worker uv add <package>`, then rebuild)
- `Dockerfile.dev` — local dev image (virtualenv at `/opt/venv`)
- `.env.example` — secrets template

- `chat/` — authenticated accepted-history chat adapter on the same shared execution runner; fixed Jev newest-message screening, general AI allowance/accounting, bounded text replies and optional public streaming. The local `save_career_context` tool stages distinct user-requested creations for fenced atomic Rails acceptance; MCP stays read-only. Replies can call read-only tools (career library, saved jobs, practice questions) on the `ai-mcp` server, with a signed token for the claim's user. `CHAT_MODEL` and the configured generative fallback support Luna/Nano.
- `live_interviews/` — the `ai-live` LiveKit Agents worker for live interviews, model-led: the
  realtime interviewer runs the conversation and code only records what it does and enforces hard
  limits. `agent.py` runs one agent for the whole interview, replacing its instructions (and
  emptying its conversation) at each question. Its tools (`keep_listening`, `ask_follow_up`,
  `give_feedback`, `retry_question`, `next_question`, `end_interview`) record what the model decided
  and ask for no reply of their own; code then has the model speak the follow-up, the feedback, the
  next opening or the goodbye (`tool_choice="none"`), strictly in order and each with a bounded start;
  a follow-up is saved, and feedback reported, only once spoken. Transcripts are matched to prompts by
  conversation item id. Tests fake the realtime ordering (late transcripts, item ids, two tools in
  one response) on a text-mode session; the realtime-only paths (VAD silence waits, the realtime chat
  sync) need a live voice check.
  The room has no coaching buttons (the candidate asks out loud); the clock, live budget, a quiet
  room (a check-in after 20 s), a candidate who stays away and End interview (the only room RPC) end
  it from code.
  `question_state.py` is the small pure place-keeper (positions, answer cap, retries, prompt
  receipts, answers captured by order); it checks structure and limits only and never judges what
  the candidate meant. Also: prose instruction builder, Rails client, report types (`reports.py`),
  an ordered LiveKit-free reporter (`reporter.py`: order, resends, heartbeat usage), usage pricing
  and full-content tracing (`worker.py` is the entrypoint). The realtime speech uses the LiveKit
  OpenAI realtime plugin rather than Pydantic AI, with LiveKit function tools; this is the
  approved live speech exception. LiveKit takes the candidate's turns on the worker (Silero VAD,
  the candidate's silence length, adaptive interruption) with OpenAI's turn detection off. Tests
  drive a real `AgentSession` in text mode with a scripted model (`tests/live_interview_fakes.py`);
  `evals/run_live_interviewer_evals.py` checks real tool choice (see
  docs/architecture/interview-sessions.md, "Live conversation mode").
- `demo_guide/` — the `ai-demo-guide` LiveKit Agents worker: a voice guide that tours demo accounts
  through the app (docs/architecture/demo-guide.md, "Phase 2 contract" and "Why a cascade"). A
  cascade: live interviews' batch transcription model hears the visitor, a text model (`gpt-6-luna`)
  answers them through LiveKit's OpenAI plugin, and a speech model reads every line aloud. Code says
  the tour's fixed lines word for word (`session.say`); the model only answers the visitor, picks an
  on-request demo by name (`show_me`, walked by code) and answers the practice interview question
  as Maya. The answer model is part of the live speech
  exception: LiveKit runs its turns and tools, not Pydantic AI. VAD turn-taking and full-content
  tracing as live interviews, but its own small code: `agent.py` (runner, tools, `run_demo_guide`),
  `usage.py` (the three models' priced heartbeat usage),
  `screen_tools.py` (the contract's page/anchor allowlists, exact RPC payloads, answers turned into
  short plain sentences), `tour_state.py` (pure stop order and skip-ahead), `work_updates.py` (the
  browser's `guide.work_update` words and repeat check; phase 3), `visitor_controls.py` (the
  `guide.pause`/`guide.resume` requests; phase 4), `reporter.py` (one ordered
  queue for heartbeats, tour stops and the finish), `client.py` (the four `/internal/demo_guide/`
  calls) and `worker.py` (builds the three models). Tools `go_to`/`highlight`/`describe_screen` call the visitor's
  `guide.*` RPC methods; failures and timeouts become a sentence and the tour goes on. `next_stop`
  records the stop and swaps in that stop's instructions; `end_tour` hands the goodbye to code. The
  conversation is cut back at each stop and past a cap. Reads no database. Like live interviews it is a
  live speech exception: the visitor's speech and the browser's screen text are not screened; screen
  text is cleaned of brackets, capped and labelled as page text, not instructions.
  `evals/run_demo_guide_evals.py` checks navigation and fact-sheet answers. Tests drive a real text-mode `AgentSession`
  (`tests/demo_guide_fakes.py`); real voice behaviour needs a live check.
- `mcp_tools/` — the standalone `ai-mcp` MCP tool server (streamable HTTP, token auth, read-only) and the generic client agents use to call it; each tool's server and client halves share one file (see `mcp_tools/AGENTS.md`)

- `mcp_tools/interview_questions.py` lists active saved practice questions with answer/feedback status and signed question references, and reads one referenced question with its answer and current feedback, with caller-owned screening.
- `mcp_tools/saved_jobs.py` exposes active saved-job listing and selected current posting summaries, with operation-bound references and caller-owned screening.
