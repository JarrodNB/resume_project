# AI safety and usage

Shared controls for provider calls, user text, telemetry, and spending. Attempt-report fields are defined in [AI tasks](ai-tasks.md#queue-messages).

[Architecture overview](../architecture.md) · [AI tasks](ai-tasks.md) · [Interview prep](interview-prep.md) · [AI safety and usage](ai-safety-and-usage.md) · [Career library](career-library.md)

## Usage Limits

LLM calls cost money, so each user has limits, checked by `AiUsage::CheckAiTaskAllowanceService`
before a task is queued (under a lock on the user row, so concurrent requests can't both pass).
The check runs these in order and fails with the first one that applies:

1. **Plan.** `Billing::ResolvePlanService` reads Rails data only (the user's `trial_ends_at` and
   `billing_subscriptions` row) and returns `trial`, `paid` or `ended`. A trial lasts 7 days from email
   verification. Paid means a subscription status of `active` or `past_due`. When the plan has
   `ended`, AI work is refused with `PLAN_ENDED_MESSAGE` ("Your free trial has ended. Subscribe to keep
   using AI features.") and the result code `plan_ended`. Mutation payloads expose it as
   `errorCode: PLAN_ENDED`, and the web app shows a subscribe prompt from that code, not from the text.
   Operations that were already queued record the failure code `plan_ended` the same way; every other refusal records `ai_usage_limit_reached`.
2. **Daily spend cap.** One hidden cap per user per UTC day, shared by general AI and spoken
   interviews: trial `TRIAL_DAILY_AI_SPEND_CAP_USD` (fallback $0.25), paid `PAID_DAILY_AI_SPEND_CAP_USD`
   (fallback $2.00). `AiUsage::DailySpend` adds the user's known task costs (general AI and every
   spoken interview stage except live conversations) and background embedding receipts created today. The worker estimates each
   request's cost from its token usage and a per-model price table (`services/ai/llm/model_prices.py`)
   and reports it with attempt reports, including unsuccessful attempts. Missing provider usage or prices
   makes accounting incomplete; unknown costs do not block tasks below the cap. When the cap is
   reached the message is exactly "You've reached today's usage limit. Try again tomorrow."
   Upgrading mid-day applies the paid cap against spend so far. A demo account's cap
   (`DEMO_ACCOUNT_AI_SPEND_CAP_USD`, fallback $0.50) instead covers everything since the demo
   started, so a demo running across midnight gets no second allowance; it gets the same message.
3. **Site-wide daily budget** (trial users only; see below). Demo accounts check the all-demo daily
   budget instead.
4. **Tasks per hour** (fallback 40, `AI_TASKS_PER_HOUR`): general tasks created in the last rolling hour.
5. **Tasks in flight** (fallback 3, `AI_MAX_IN_FLIGHT_TASKS`): `queued` tasks from the last 15
   minutes (older ones are treated as stuck). Tasks waiting on the user's answer don't count.

`users.daily_ai_spend_cap_microdollars` is an operator override set from the Rails console. It wins
over the plan's cap size. It never grants AI access: an ended plan is always refused, override or not.
Plans, the trial and Stripe are covered in [billing](billing.md).

**Caps and spend are never shown to users.** No GraphQL field exposes them, and no refusal message
contains an amount. Hourly and in-flight limits use the environment defaults only. Spoken
interviews have their own start and in-flight limits (`INTERVIEW_SESSIONS_PER_HOUR`, fallback 10, and
`INTERVIEW_MAX_IN_FLIGHT_OPERATIONS`, fallback 3) but share the daily spend cap above. Written interview
question practice remains general AI. Every spoken stage still has its own durable cost and unknown
usage records; only its session's hourly admission is shared. Legacy fixture operations also
use the interview limits, retaining their existing individual hourly admissions. Live
interviews add a hidden **live budget** in dollars of actual live cost (US$0.50 over the trial,
US$1.00 a UTC day paid; US$0.20 left to start; none for demo accounts), never shown to users. It is live mode's only per-user limit: live
conversation costs are recorded on their task and the ledger (and count toward the trial site-wide
limit) but are left out of the hidden daily cap total, so a live session never blocks other AI work. See
[time, live budget and heartbeats](interview-sessions.md#time-live-budget-and-heartbeats),
[spoken session accounting](interview-sessions.md#http-execution-accounting) and
[cost accounting and verified receipt reconciliation](ai-cost-accounting.md). The retained
paid verification database has an additional global allowance/unknown-receipt stop independent
of the per-user limits.

The real browser-QA overlay opts into `INTERVIEW_LOCAL_TESTING_UNMETERED=true`. Only
development honors this mode: spoken-interview plan, daily-cap and hourly and verification spend/unknown
gates are skipped, while cost records, concurrency, execution limits and all general AI
admission stay intact. It does not forgive, erase or assign zero to unknown costs.

One limit sits above the trial users: the **site-wide daily budget** (fallback $5.00,
`AI_SITE_DAILY_BUDGET_USD`; 0 stops all new trial AI work). `AiUsage::SiteDailySpend` adds known general AI, spoken interview and
embedding costs from rows created this UTC day, across all users except those with a paid subscription:
paid users' spend does not count toward the total and paid users are never refused by it. When an account is deleted, its spend is first added to anonymous daily totals (`DeletedAccountAiSpend`) that the total also counts, so deleting an account does not reset it. Once the total reaches the
budget, the allowance check refuses general AI and spoken interview work for trial users, including the next
step of an interview already running, until midnight UTC. Embedding jobs count toward the total
because they are billed, but they are not refused: they have no admission step and nobody waits
on them. The check runs under the user row lock, so the total is cached for 30 seconds and read
through `created_at` indexes. Spend can overshoot by what's recorded during that time or by work
already running, and unknown costs add nothing. Development-only unmetered interview testing skips this check too.

Demo accounts ([demo guide](demo-guide.md)) don't count toward that budget and aren't refused by
it. They have the **all-demo daily budget** instead (fallback $3.00, `DEMO_DAILY_AI_BUDGET_USD`):
`AiUsage::DemoDailySpend` adds the same kinds of cost for demo accounts' rows created this UTC day,
plus deleted demo accounts' totals (`DeletedAccountAiSpend.demo`). Once it is reached, demo accounts
get the same site-limit refusal until midnight UTC; real trial users are unaffected. It is cached
for 30 seconds like the site total.

Separately, Rack::Attack throttles requests (`config/initializers/rack_attack.rb`): sign-in by
IP and by email, sign-up by IP and by mailbox, session bootstrap by IP, and `/graphql` by persisted-session user and by IP. Throttled
requests get a JSON 429 with `Retry-After`.

## Decisions

- **OpenAI** as the LLM provider. Generative agents (parsing, sorting, gap analysis, tailoring,
  interview questions, and interview feedback) default to `gpt-6-luna` with reasoning
  disabled and fall back to `gpt-5-nano` on a rate limit, 5xx, or connection error.
  A failed output check retries the same model. General text screening selects Jev,
  local Llama Prompt Guard, or a configurable LLM as primary and fallback. Spoken interview
  preparation and dialogue default to disabled Luna reasoning. Set
  `INTERVIEW_PREPARATION_THINKING` and `INTERVIEW_DIALOGUE_THINKING` independently
  to `false`, `true`, `minimal`, `low`, `medium`, `high`, or `xhigh`.
  `INTERVIEW_PREPARATION_MODEL` and `INTERVIEW_DIALOGUE_MODEL` pick the live question-writing
  and reply models: Luna or Terra.
  Root Compose reads these from the root `.env` or shell; the retained QA launcher
  reads them from its configured AI environment file. Recreate the interview runtime
  after changing them; these settings do not affect queued agents.
  Luna was selected for its lower cost and latency in the October 2026 synthetic evaluations.
  Quality varies between runs, and interview quality scores were lower than GPT-5 mini's;
  this is a cost and latency preference rather than a claim of better quality on every task.

- **Prompt versions are stamped on traces.** Each prompt module has a version constant. The
  agent run records it on the Logfire spans for that call, so a task that screens text and
  then generates still shows which prompt produced which call. `LOGFIRE_ENVIRONMENT`
  labels the trace with the environment.

- **An agent run stops at a modest cap, and the task fails.** Each run allows 6 model requests
  (the first answer, two output-validator retries, and the same three after a switch to the
  fallback model), no tool calls, 64,000 output tokens, and 128,000 total tokens. The library
  default of 50 requests is a loop these agents never need. Queued agents have no tools, so a
  tool call fails the run. Chat replies are the exception: they allow two read-only MCP tool
  calls and 12 requests (see [chat tools](chat.md#tools-mcp)). Reasoning tokens count as
  output. The token caps are checked after the response, so one over-limit response is billed
  once and the task is not retried. A hit raises `UsageLimitExceeded`. The worker publishes
  `failed` on the first attempt, with no partial resume, analysis, or section. A wall-clock
  timeout stays retryable, because the same run may finish next time. A cap on the Jev screen
  fails the task the same way. Screening outages omit text only when recovery also fails.
  Complete-draft tailoring shares one deadline across preparation and all writers.
  Screening has bounded concurrency; at most three independent section
  writers run together. A failure cancels and awaits outstanding requests before reporting
  an outcome. Received responses remain billable; cancelled requests without usage mark
  the attempt incomplete.

- **Evals for every agent.** Pydantic Evals defines the test cases and evaluators and runs
  them locally and in CI. Scores go to Logfire for comparison across prompt and model
  versions. Faithfulness (no invented experience) is the top metric, because it's the
  product's core promise.

- **Logfire telemetry configured through environment variables.** `LOGFIRE_TOKEN` enables
  remote export; without a token the worker and evals run without remote tracing or login.
  `LOGFIRE_ENVIRONMENT` labels environments. Each task and eval run flushes in a `finally`
  block with a five-second total caller wait. One daemon flush runs at a time, with no
  queued attempts if an exporter stalls. Task privacy is captured at span creation and masked
  synchronously before export, including attributes, events, exception text, and status.
  Model requests and search queries use contact placeholders; application responses restore
  contact values. Imports attach detected contact to the same object before their first
  screen; it remains active through exception logging and parent span completion.
  Import spans omit task input metadata before detection because filenames can contain PII.
  Concrete request transcripts contain masked requests. Other resume content and missed
  contact can still leave the app when remote export is enabled.

- **User-written text is screened before it enters a prompt.**
  `USER_TEXT_SCREEN_MODEL` and `USER_TEXT_SCREEN_FALLBACK_MODEL` each select Jev
  (`typesafe:jev-1.13.0`), local Llama Prompt Guard
  (`meta-llama/Llama-Prompt-Guard-2-22M`), or `llm`. The `llm` choice resolves through
  `USER_TEXT_SCREEN_LLM_MODEL`, which defaults to `openai:gpt-5-nano` and must have a known
  price. `USER_TEXT_SCREEN_TIMEOUT_SECONDS` limits one input's primary and fallback work.
  All three choices judge prompt injection only. Jev answers one yes/no question about
  attempts to override, reveal, or ignore instructions; code blocks when its yes-confidence
  reaches 0.7. Each Jev call has a three-second cap within the remaining deadline. Local
  Llama splits long inputs into overlapping token-bounded chunks and classifies up to four
  concurrently. The LLM returns one strict boolean and no Jev confidence margin.
  A block does not trigger fallback. An attempted failure uses the selected fallback
  within the remaining deadline; choosing the same option twice disables recovery.
  Missing Jev credentials prevent a Jev call. Exhausted time or failed recovery leaves
  the input unchecked. Usage caps and external cancellation propagate. Screening models
  are exempt from recursive input screening. The scoped spoken-interview runtime keeps
  its fixed Jev primary and Nano fallback for its separate provider accounting.
  A short phrase check blocks obvious instruction-override wording without a model call. The
  saved-record path is `screen_records`: adapters select only fields a workflow uses,
  skip persisted approvals or matching in-run fingerprints, and batch pending records
  into as few labeled blobs as fit. Records stay whole; metadata never enters classifier
  text, and saved records always use `check_phrases=False`. A rejected blob fails the
  entire call, with no partial receipts or source approvals. Required batches stop the
  workflow; optional batches are omitted together. Complete-source caps still apply
  when every field is already approved. One-off messages and uploads keep using the
  direct text screen. Generated output is trusted through its validated server provenance;
  saved interview dialogue has the separate `trust_interview_dialogue` API. Interview dialogue
  and live interviewer instructions are deliberately not screened: the interview agents' only
  actions are moving, restarting or ending the owner's current interview through Rails-checked
  callbacks, and they read nothing beyond the dispatched owner-scoped inputs. The exception
  ends if an interview agent gains a tool that reads other records or acts outside the current
  interview (see `services/ai/screening/AGENTS.md`).
  Only session and record-screening code mutate source coverage directly.
  Large sources use 4,000-character chunks with 300 characters of overlap by default.
  A live synthetic comparison of 2,000, 4,000, and whole resumes found identical decisions
  across 14 documents; 4,000 required 25 calls versus 48 for 2,000. This supports the lower
  request count, not a claim of better detection than whole resumes. The 2,000 setting
  remains available for repeat evaluation. Boundary overlap is intentional repeated text, not a
  second screening pass. All chunks must pass; a late rejection discards the entire item.
  Trusted builders bind exact assembled prompts to screened sources. Every generative
  agent retains an official input capability: it checks unknown direct input and user/tool
  history without screening an already covered prompt again. Coverage never uses substring
  removal or a caller boolean. Output-validation retries and provider fallback reuse the
  execution's prompt coverage; later deliveries start fresh prompt coverage. Saved library
  field checks rebuild exact source coverage from the database snapshot. Final queue results
  report successful field names even when generation fails. Rejected or unavailable checks
  remain unchecked. These approvals have no expiry or policy version. Text over a shared
  character cap is rejected before it is stored and again before a screening or generative call (`TextLimits` in Rails,
  `services/ai/text_limits.py` in the worker): a resume extract over 80,000 characters or 30
  PDF pages, one screened string over 80,000 characters, or an assembled prompt over 120,000
  characters. Those failures tell the user the text is too long. They are not reported as
  unsafe, and rows are not silently truncated. A request body over 8 MB is a
  JSON 413. Provider screening usage is reported under its actual model and counts
  toward the daily spend cap, including completed responses before later failures and validation
  retries. Missing usage stays explicitly unknown. JEV token rates are TypeSafe's published
  $0.042 per 1M input tokens (output free), from https://docs.typesafe.ai/models (checked 2026-10-05).

- **AI budget uses known costs, including unsuccessful attempts.** The worker collects
  screening, generation and query-embedding responses at their request seam, before output
  validation, run limits or later failures can discard usage. Each concrete fallback model
  is observed separately. Accounting does not depend on telemetry export. Costs use the
  worker's local price table and integer micro-dollars; provider charges without usage or
  pricing stay unknown rather than being estimated as zero. An unfinished report is sent
  before execution, so a stopped worker or failed final publication leaves an unknown marker.
  Exact charges for such attempts require verified provider receipts. The operator-only
  `ai_usage:reconcile` import dry-runs by default, retains prior evidence, and applies each
  verified replacement once. It cannot infer missing user-level charges from account-wide invoices.
  `ai_usage_attempts` records each execution independently of task outcome.
  `ai_usage_entries` stores one typed row per reported provider response (stage, provider,
  model, token, audio and character counts, cost), so spend can be grouped in plain SQL.
  A NULL count was not reported; a NULL cost is an unknown price. Task totals on `ai_tasks`
  are a cache that always equals the sum of the task's entry rows; `AiUsage::AttemptEntries`
  is the only writer and returns the total change for the caller to apply.
  Under the task lock, final reports add known totals once, including retries and late or
  out-of-order reports. Finished tasks keep their outcome. Legacy messages without an
  attempt identity assign totals only when their outcome can still apply. Daily totals use
  the UTC day; unknown costs flag incomplete accounting and do
  not independently block work. The existing hourly and in-flight caps remain in place.
  Deploy the Rails migration/consumer before the new worker message format. This accounting
  covers queued AI tasks and their query embeddings. Independent Rails career-library/interview
  Q&A embedding batches retain separate durable receipts included in general/combined spend;
  paid eval runs retain their separate execution paths. Queued Luna uses standard service and
  a fixed 30-minute cache lifetime; writes are priced separately. Old Luna receipts without
  cache-write counts are flagged incomplete without changing their known totals.

- **Rack::Attack on Rails.cache for request throttling.** No Redis: the dev memory store and
  production Solid Cache are enough at this scale.
