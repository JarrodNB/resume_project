# AGENTS.md — services/ai/agents

## Purpose

Pydantic AI agents, one per file. Each has a Pydantic `output_type` from `schemas/` and its
instructions from `prompts/`.

## Contents

- `resume_parsing_agent.py` — resume text -> `ParsedResume` through three bounded concurrent
  full-source extractions: experience; projects/skills; profile/education/certifications.
  Experience highlights are copied directly from the full extracted text without list-marker
  eligibility rules, then checked against the source by the worker. Source screening is shared once; the parser owns stable assembly, combined request/token
  limits, deadline and cancellation. Result `model_usages` prices each answering group;
  worker attempt accounting remains authoritative for concrete fallback requests.
  `format_resume_user_prompt` fences the file as data and neutralizes a resume tag even
  when it contains a space or a newline;
  `parse_resume_text(text, model, thinking, timeout_seconds)`
  returns a `ResumeParsingRun` (`parsed_resume`, `usage`)
- `parse_job_posting_agent.py` — pasted or cleaned scraped ad -> `ParsedJobPosting` (title, company, optional
  location and url, requirement, responsibility, and nice-to-have lines copied from the ad);
  its output validator retries with
  `find_parsed_job_problems`; `parse_job_posting(text, model, thinking, timeout_seconds)` returns
  the `ParsedJobPosting`
- `parse_scraped_job_posting_agent.py` — selected scraped ad -> `ParsedJobPosting` using the
  same instructions, source validator and bounded execution as the pasted parser. Its input
  capability checks size, exact fenced source and absence of history; it does not classify
  prompt injection. No tools/private context and no source approval for downstream agents.
- `gap_analysis_agent.py` — labeled job requirements + career library -> `GapAnalysis` (a
  verdict per requirement citing library labels); its output validator retries with
  `find_gap_analysis_problems` messages; `analyze_gaps(prompt, model, thinking, timeout_seconds)`
  returns the `GapAnalysis`
- `user_text_screen_agent.py` — user-written text -> `UserTextScreen` (one bool question on
  `typesafe:jev-1.13.0`); `screen_user_message` returns the screen, model name, confidence, and
  usage. The screening policy owns outage fallback, not this agent
- `user_text_fallback_agent.py` — prompt-injection question as a strict boolean on the
  configured screening LLM.
  A true answer blocks; no fabricated JEV confidence. Exempt from
  input screening to prevent recursion; concrete requests use normal task accounting
- `resume_tailoring_agent.py` — one written section -> `TailoredSectionDraft`; its output
  validator gives one repair chance for unusable shape or unknown labels through
  `find_section_problems`; `write_resume_section_async` supports
  concurrent draft generation and `write_resume_section` remains a standalone sync entry.
  Both return the draft and usage. It writes prose with instructions not to invent
  employers, titles, tools, dates, metrics, or responsibilities; users review it before saving

## Local Rules

- Every generative agent declares `capabilities=[InputGuardrail(guard=screen_prompt)]` in its
  constructor. The guard enforces current-execution coverage before generation. Trusted
  builders bind exact prompts to screened source values; unknown direct input and history
  are screened, while approved sources do not incur a second assembled-prompt pass.
  Keep existing structured-output validators. Both safety classifiers are exempt to prevent recursion.
  The scraped-ad parser instead uses a source-only guard under its explicit limited exception;
  do not widen that exception to history, tools, pasted ads or downstream job consumers.
- Study-guide generation uses a bounded-text guard without injection classification,
  while retaining output validation and usage limits. It grants no source approvals.
- Every agent also declares `ConversationLogging()` to observe validation feedback and
  exhaustion. Logging owns its state and presentation; agents keep their validation policy.
- Create agents with `defer_model_check=True` and pass the model per run (from
  `AISettings`), so importing an agent never needs an API key and tests can override it
  with `agent.override(model=TestModel())`.
- Expose a plain entry per agent that handlers and eval runners call. It names the agent's
  own model, thinking, prompt version and deps, then calls `llm/run_generative_agent.py`, which
  owns the rest: the overall deadline shared with earlier screening
  (`AISettings.llm_run_timeout_seconds`, below the `ai_tasks` visibility timeout; `TimeoutError`
  is retryable), `agent_usage_limits` (`UsageLimitExceeded` fails the task on the first
  attempt), `generative_model` (primary, then `gpt-5-nano` on a provider error), and the
  prompt-version stamp. Output that never validates raises `GenerativeOutputInvalid`; handlers
  choose the user-facing message. Entries return only the output. They never report usage or
  model names: `llm/usage.py` records every real request, including ones whose output was
  rejected. Agents with streaming, tools-as-results or their own request budgets
  (`chat_agent`, `spoken_interviewer_agent`, `resume_parsing_agent`,
  `resume_tailoring_agent`) have not moved to the shared run yet.
- Safety screening has its own recovery policy.
- Every agent has an eval dataset and runner in `evals/`.

- `interview_questions_agent.py` — bounded fit/motivation, behavioral, hypothetical, technical and knowledge generation/replacement with category scope,
  count, label-leakage, duplicate, and temporary evidence-ID validation; IDs resolve to exact saved excerpts after generation.
  Quality checks run in `evals/run_interview_questions_evals.py`.

- `interview_feedback_agent.py` — bounded structured coaching and illustrative examples.
  Runtime validation checks nonblank output and at most two placeholders, then normalizes exact evidence excerpts, dropping
  invalid optional quotes without failing feedback. Examples allow natural paraphrasing;
  personal-fact grounding is instructed in the prompt and assessed in quality evals.
  Knowledge feedback permits subject corrections from model knowledge while forbidding invented personal experience.
  Trusted dependency scope selects a separate knowledge instruction file, so personal-fact-only scaffold rules never reach knowledge provider requests.
  Knowledge examples retry when they exceed 120 words; output schema descriptions distinguish subject corrections from personal-fact examples.
  Quality checks run in `evals/run_interview_feedback_evals.py`.

- `spoken_interviewer_agent.py` — fresh single-run structured spoken follow-up with an
  advance-intent tool. The real runtime injects its conversational newest-message guard
  and readable prepared context and accepted public dialogue; the fake executor retains its existing guard. Masking
  remains active; its model wrapper registers every concrete dispatch with Rails. This approved
  spoken path intentionally keeps gpt-6-luna without generative model substitution;
  the configured prompt-injection screening fallback remains. Offline eval fixture checks are in
  `evals/run_spoken_interviewer_evals.py`; paid quality checks are deferred.

- `live_turn_decider_agent.py` — after each live-interview candidate turn, judges what they meant
  (`LiveTurnDecision`: still answering, done, asking the interviewer, a hint, repeat, feedback,
  skip or menu choice, plus an optional short follow-up). A fresh single-run agent with no tools:
  `gpt-6-luna`, minimal thinking, one request, no fallback, a 4-second limit; the live controller
  falls back to a safe step on any failure. Its input guard checks only the exact rendered prompt
  and size (spoken turns are the approved no-classifier exception); contact masking hooks as in
  the spoken interviewer; traces keep usage and cost but no content (`include_content=False`).
  Usage is added up by the live adapter and billed in heartbeats. Evals:
  `evals/run_live_turn_decider_evals.py`.

- `library_review_agent.py` — section-scoped red/yellow/green assessments with short reasons and up to three
  distinct focused questions per detail about missing evidence;
  validates complete short-label coverage. It does not rewrite text or rate employability.
- `library_edit_agent.py` — one-field revisions with a proposed assessment and a deferred
  `ask_user` tool for one missing fact. Saved questions/history are trusted server records;
  only new feedback/answers and unchecked used library fields are screened by its handler.

- `interview_session_feedback_agent.py` — qualitative completed-session coaching with exact answered-question coverage and aggregate output bounds.

- `chat_agent.py` — career discussion with scoped MCP reads and an attempt-local career-context save proposal with the exact newest-message conversational guard, bounded plain-text reply and stream-safe request masking. Accepted public history is supplied only by Rails.

- `chat_summary_agent.py` — bounded rolling memory of server-selected accepted dialogue; exact trusted prompt guard, no repeated screening, shared chat provider accounting.

- `summary_generation_agent.py` — guarded missing-summary writer with bounded text and frozen-source citation validation.

- `interview_memory_anchor_agent.py` compresses every answer sentence into an ordered cue. Exact copied-sentence coverage and a 600-character bound are validated; no library facts or missing lessons are added. Quality fixtures and the optional live runner live in `evals/run_interview_memory_anchor_evals.py`.
