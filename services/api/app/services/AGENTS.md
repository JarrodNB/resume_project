# AGENTS.md — services/api/app/services

## Purpose

All business logic, as service objects grouped by domain folder.

## Contents

- `chat/` — private saved chat pagination and durable execution policy. `ContextPlanService` checks uncovered accepted dialogue without copying sources into claims and fixes rolling-summary checkpoints; summaries, replies and optional career-context save proposals commit atomically. No provider calls occur in Rails.

- `screening/record_approvals_service.rb` — one recorder for unified `record_screening` receipts
  (career library, job, gap response, interview question). Its `RECORD_TYPES` registry owns each
  type's screened fields, owner/task scope and extra checks; a field is approved only when its
  fingerprint matches the locked current value (and the task snapshot where one exists).
  Accepted chat replies explicitly enable owned active-job receipts after locked claim fences;
  other taskless callers remain limited to career-library records.
  Spoken preparation/turns produce no screening approvals.
- `billing/` — plan and Stripe subscriptions (see [billing](../../../../docs/architecture/billing.md)). `resolve_plan_service.rb` derives the plan from Rails data only.
  `gateway.rb` + `stripe_gateway.rb` are the only Stripe seam (config `config.x.billing_gateway`; specs use
  `FakeStripeGateway`). `start_checkout_service.rb` makes one Stripe customer per user and returns the Checkout URL;
  `start_portal_service.rb` opens the Stripe Customer Portal (manage billing). Account deletion cancels a live subscription first
  (`accounts/delete_account_service.rb`).
  `sync_subscription_service.rb` copies Stripe's current subscription state onto `billing_subscriptions`.
- `application_service.rb` — base class: `self.call(...)`, `success(value)`, `failure(errors)`
- `service_result.rb` — immutable result: `success?`, `value`, `errors`
- `records/destroy_record_service.rb` — generic destroy for an already-authorized record;
  deleting a career library entry queues an embedding sync; deleting a job detaches retained
  interview navigation through committed snapshots while preserving dialogue and turn revisions
- `embeddings/open_ai_embedding_client.rb` — `embed_texts(texts)` via the OpenAI embeddings API
  (batches of 500, raises API errors for the job to retry); `configured?` checks
  `OPENAI_API_KEY`. The only place Rails calls OpenAI
- `embeddings/mask_contact.rb` — `MaskContact.mask(text, user)` replaces that user's known
  name, contact email, and phone with «name», «email», and «phone»
- `job_board/search_clean_job_data_service.rb` — server-only CleanJobData list search; returns
  ordered, validated US listings and an opaque next cursor without persistence or detail calls.
  Uses `CLEANJOBDATA_API_KEY`, fixed HTTPS endpoint, an eight-second overall deadline, and at
  most one retry for the documented per-second 429 message. Country confirmation uses only
  `locations[].country_code`; mixed-country listings retain only US rows.
  `listing_location.rb` shares confirmed-label/city/state formatting and original-text fallback
  with new imports, including legacy catalogue snapshots; existing Jobs stay unchanged.
  Contract references: https://cleanjobdata.com/docs/api/jobs and https://cleanjobdata.com/docs/api/errors.
- `job_board/search_catalogue_service.rb` — shared catalogue search and 24-hour page cache.
  Cache identity includes a normalization revision and all effective filters/sort to bypass older normalized pages. Date-filtered pages refresh after 15 minutes.
  Accepts keyword, remote-only, explicit experience-level selections, validated optional filters/sort, and exact cursor; returns ordered `JobBoardListing` records,
  retrieval time, next cursor, and stale/errors metadata. Keyword normalization collapses
  spaces, trims outer whitespace, and lowercases letters while preserving punctuation
  and quote characters. Case variants share provider requests, cache pages, and locks;
  cursors stay exact and remote filters stay distinct. `experience_levels.rb` validates
  EN/MI/SE/EX and deduplicates in provider-code order for HTTP, cache identity and locks.
  Empty selections omit the HTTP filter; an explicit all-four selection stays distinct.
  The bounded provider call runs under a transaction advisory lock for the exact page;
  sorted listing upserts prevent overlap deadlocks. Failed refreshes preserve old pages.
  Catalogue payloads contain only the provider client's normalized fields; JSON avoids
  duplicating its optional field schema, and UUIDs remain separate from provider IDs.
- `job_board/search_filters.rb` — validates and canonicalizes provider date, city/state, employment, remote type, salary, company, and sort preferences for HTTP/cache identity.
- `job_board/suggest_locations_service.rb` — authenticated fixed-endpoint US city/state lookup, with bounded query/results and a five-second deadline. Provider credentials and raw responses stay server-side.
- `job_board/saved_job_lookup.rb` — read-only owner-scoped source/URL matching shared by search and import.
- `job_board/import_listing_service.rb` — copies a shared listing into an owned Job under
  the user's row lock. Returns `{ job:, warnings: }`; repeat listing IDs or application URLs
  differing only in fragments/tracking parameters reuse an owned Job without changing edits.
  Saved Jobs retain their own snapshots. Oversized URLs are omitted, never shortened.
  `listing_description.rb` reads HTML as plain text and copies bullets only under known
  headings, plus the sentences of inline "Label: paragraph" blocks with a known label;
  neither helper calls the provider or AI.
- `jobs/` — `create_job_service.rb`, `update_job_service.rb`, `move_job_to_stage_service.rb`;
  `build_pipeline_service.rb` picks each owned job's single Home next step (`jobPipeline`) in
  three queries (jobs, newest owned analyze_gaps/tailor_resume per job via DISTINCT ON, resume job ids);
  shared screening records successful used-field checks for the task's owned Job;
  edits lock/reload and clear changed field checks through `ScreenedFields` atomically;
  `start_job_scraping_service.rb` (accepts public HTTP(S) posting links, preserves general
  paths/queries and canonicalizes LinkedIn links to `https://www.linkedin.com/jobs/view/<id>/`,
  rejects a job the user already saved, enqueues
  `scrape_job`); `create_job_from_posting_service.rb` saves scraped and pasted results with
  shared validation/mapping and owned URL reuse. Scrapes use the task's canonical URL;
  `start_job_posting_parse_service.rb` (rejects a blank or oversized paste, enqueues
  `parse_job_posting`); pasted results use the posting's link, or nil. A blank link is not
  used to find an existing job.
- `gap_analysis/start_gap_analysis_service.rb` — checks the job has requirements, responsibilities, or nice-to-haves, the career
  library isn't empty, and no analysis for this job is already running (within the in-flight
  window), then enqueues `analyze_gaps` with the job as task `subject`; the result stays on the
  AiTask (`Job#latest_gap_analysis`)
- `gap_responses/save_gap_response_service.rb` — saves an answer on a job by requirement text;
  optionally creates a career context entry (see `gap_responses/AGENTS.md`)
- `gap_responses/set_gap_dismissal_service.rb` — dismisses or restores one requirement of a job
- `demo/` — temporary demo accounts from demo links (see `docs/architecture/demo-guide.md`).
  `start_demo_service.rb` checks the link, its daily cap and the all-links daily cap under one
  shared advisory lock, creates the confirmed demo user and counts the visit; `copy_sample_data_service.rb` saves the made-up
  `maya_sample_data.rb` through the normal profile, library and job services, marked as screened;
  `delete_expired_demo_accounts_service.rb` destroys expired demo users in id-ordered batches
  (keeps AI spend totals). Demo users (`User#demo?`) are refused password changes and billing, get
  no email, have their own AI spend caps (`AiUsage::DemoDailySpend`) and stop authenticating at expiry.
  The voice guide (phase 2): `join_guide_service.rb` signs the LiveKit token for the demo's one open
  `DemoGuideConnection`; the agent's callbacks run `claim_guide_connection_service.rb`,
  `record_guide_heartbeat_service.rb`, `record_guide_tour_stop_service.rb` and `finish_guide_service.rb`
  behind `guide_connection_access.rb`; `guide_allowance.rb` holds its time and spend limits,
  `guide_bill.rb` its `demo_guide_conversation` bill, and `recover_guide_connections_service.rb` ends quiet rooms.
- `users/update_profile_service.rb` — name, contact details, links, and summary; blank strings
  are cleared; does not queue an embedding sync (the summary is read live)
- `experiences/move_highlight_service.rb` (moves a highlight within or between roles, keeping its id, and
  renumbers positions in both roles)
- `career_library/save_library_entry_service.rb` — the one create/update path for experiences,
  projects, education, skills, certifications and career context entries (the `create*`/`update*`
  mutations call it directly): owner lock, normalization, size cap, screening discard, embedding
  sync. A new skill goes after the user's highest position; an edit leaves position alone
- `skills/validation_errors.rb` — skill duplicate-name messages used by that service
- `career_library/` — duplicate matching and merging of experiences, projects, and educations,
  emptying the library (`clear_career_library_service.rb`), reordering of library entries, and
  syncing library embeddings (see `career_library/AGENTS.md`)
- `ai_tasks/enqueue_ai_task_service.rb` — checks the user's AI usage limits and creates a
  queued AiTask under a user row lock (optionally attaching its `source_file` blob), then
  publishes it to `ai_tasks`
- `ai_tasks/apply_ai_result_service.rb` — applies an `ai_results` message (idempotent, row
  lock), delegates attempt accounting to `record_attempt_usage_service.rb`, and triggers the
  existing task subscription only when the task outcome changes; a
  completed `scrape_job` saves its Job in the same locked transaction (task `subject`), or the
  task fails if the Job can't be saved. Complete tailoring drafts stay in task results;
  applying a result never changes their reference commands. Attempt IDs deduplicate usage
  independently, including late reports after a finished outcome.
- `resume_tailoring/start_resume_tailoring_service.rb` — queues `tailor_resume`, or returns the
  task already in progress or an unsaved draft with at least one browser-supported,
  non-omitted section whose content is an object; checks saved resumes and resumable work
  under the enqueue user lock before allowance checks. Accepted tasks without a saved resume
  allow fresh work; stores only job ID, optional completed comparison ID and summary setting;
  Python reads the current owned contact, library and gap responses
- `resume_tailoring/save_tailored_resume_service.rb` — creates the Resume and sections once
  (`accepted_at`), under owner-then-task locks, blocking another saved resume for the job;
  uses the supplied edited sections in order with contact first (the owner's default order when none are sent) and persists summary inclusion independently so hidden summary text can be retained. An explicit empty
  selection is rejected; omitting the argument uses the original draft. Deleting the job
  keeps the resume
- `resume_tailoring/update_resume_sections_service.rb` — replaces section `content` on a saved
  resume (`updateResume`) and optionally changes section order (contact stays first) and summary inclusion under owner/resume locks; type and title stay put
- `billing/resolve_plan_service.rb` — the user's plan (trial, paid or ended), trial end, period end,
  cancel-at-period-end and hidden daily spend cap (override wins; an override also grants AI access).
  Reads Rails data only; everything else asks it instead of re-deriving the plan
- `ai_usage/check_ai_task_allowance_service.rb` — plan, daily spend cap, trial-only site cap, tasks per
  hour and tasks in flight (hourly/in-flight within separate general/spoken-interview buckets;
  `config/initializers/ai_usage_limits.rb`). Messages never contain amounts; `refusal_code` maps a refusal to
  `plan_ended` or `ai_usage_limit_reached`
- `ai_usage/daily_spend.rb` — a user's known spend today (UTC) across tasks and background embedding receipts, for the hidden cap only (live conversation tasks excluded)
- `ai_usage/embedding_accounting.rb` — commits each background embedding marker/receipt on
  an independent connection so source/vector rollbacks cannot erase provider charges
- `ai_usage/reconcile_receipt_service.rb` — operator-only verified receipt import with default
  dry-run, owner scoping, idempotency and retained evidence; see `docs/architecture/ai-cost-accounting.md`
- `resume_imports/start_resume_parsing_service.rb` — validates a PDF/DOCX upload (type from
  file bytes, 5 MB max) and the AI usage limits, stores it in S3, enqueues `parse_resume`
- `resume_imports/import_parsed_resume_service.rb` — imports a reviewed `ParsedResume` into
  the career library and fills blank user profile fields (contact, summary) once per task
  (`accepted_at`, row lock, one transaction); entries matching the library are merged, with
  the counts (added, merged, and added per section including skills) in
  `result["import_summary"]`; creates no resume
- `resume_imports/validate_parsed_resume_shape_service.rb` — rejects client JSON whose
  structure the import can't walk (wrong object/list types) with error messages, not a 500

- `chat/` owns general-allowance admission, exact source-approved history, atomic message acceptance, per-request usage receipts, and feature policy behind shared AiExecutions jobs/runner/stream grants. Lock owner, conversation, operation and task; keep network I/O outside transactions.

## Local Rules

- `ai_executions/` coordinates fixed-origin nudges and bounded recovery of known
  idempotent queue jobs. It also owns the leased lifecycle of claimed chat and interview
  operations: `OperationLifecycle` (lock order, attempt/generation fencing, lease and deadline,
  retry budgets, failure handling, dispatch and recovery scheduling) plus the shared
  `RenewClaimService`, `FailOperationService`, `RecoverOperationService`,
  `ScheduleOperationService` and `ScheduleRecoveryService`. Each feature supplies a small
  `OperationPolicy` (`chat/operation_policy.rb`, `interviews/operation_policy.rb`) for what
  differs; add a new rule there, not a parallel service. Claim, accept and eligibility rules
  that depend on feature data (revision, recordings, allowance) stay in `chat/` and `interviews/`.

- Name services `<Verb><Noun>Service` in a domain module: `Jobs::MoveJobToStageService`.
- Subclass `ApplicationService`, take keyword arguments in `initialize`, expose only `call`.
- Always return a `ServiceResult` via `success`/`failure`; never raise for validation errors.
- Services receive private records already scoped to the user; they don't do authorization lookups.
  Job Board catalogue search is the shared provider-data exception documented in the API guide.
- Multi-record changes run in a transaction (see `CareerLibrary::SaveLibraryEntryService`).
- A service that changes career library text enqueues `CareerLibrary::SyncLibraryEmbeddingsJob`
  for the user (import, merge, highlight moved to another role, library deletes, and every
  `CareerLibrary::SaveLibraryEntryService` create/update do today).
  Profile updates do not: the summary is read from `users`, not from embeddings.

- Certification create/update goes through `CareerLibrary::SaveLibraryEntryService` like the other library kinds.

- `interview_prep/` — numbered set generation, explicit answer saving, revision-fenced question tasks, and set deletion. Preparation uses `EnqueueAiTaskService`'s optional `prepare_task` callback under the user lock after allowance checks; publication follows commit.

- Interview question result application uses `interview_prep/apply_questions_service.rb` under owner-then-task locks in `ApplyAiResultService`. Five-slot generation is atomic; replacements check task identity/revisions and current-set distinctness, then clear only that slot’s answer and feedback. Failed/obsolete results preserve content and retain usage once.

- Interview feedback application uses `interview_prep/apply_feedback_service.rb` under the same owner/task lock order; feedback stores reviewed revisions and never changes the answer.

- `interviews/` — spoken interview lifecycle, private media reservations/sealing,
  library-informed preparation and atomic ready-state role/question acceptance,
  reference-only execution claims, scalar preparation choices and no preparation screening,
  claim-bound speech, transactional delivery for every operation/retry, exact-lease
  watchdogs, explicit startup adoption of legacy work, and bounded scheduled cleanup. Lock owner, interview, live connection,
  ordered questions, messages, then operation/prompt-help record/task/media; perform object/provider I/O outside locks and recheck
  authority before committing. Submission requires owned ready unexpired audio for
  the current question. Keep deletion tombstones for delayed-write reaping and preserve
  billing records when scrubbing expired dialogue. See `docs/architecture/interview-sessions.md`.
  Public GraphQL interview endpoints require owner scoping and unexpired sessions;
  snapshots exclude execution secrets. New real sessions require the dedicated runtime.
  Prepared sessions persist one preparation-task hourly admission before acknowledgment;
  `interviews/check_operation_allowance_service.rb` validates each bounded child's immutable
  root link. Interview in-flight checks include every spoken stage,
  independently of general AI limits; daily spend is one shared total across both scopes.
  A live connection's provider bill (`AiTask::LIVE_BILL_TASK_TYPES`, opened by
  `interviews/live_conversation_bill.rb`) stays queued for the whole conversation, so it is
  excluded from in-flight checks and from the hidden daily spend; the hidden live budget
  (`interviews/live_allowance.rb`, counted from these bills' cost) is its limit.
  `interviews/local_testing.rb` defines automatic development-only unmetered QA behavior:
  spend/start gates may be skipped, but cost records, general AI limits and resource caps remain.

- `interview_preferences/` — shared avoided-question persistence, bounded idempotent saves, and owner-scoped immutable snapshots. Saved source text must come from authorized persisted records, never arbitrary browser text; preserve immutable generated/manual origin and exact wording approvals independently of source deletion.

- `interviews/avoid_prompt_service.rb` saves the current opening/follow-up as a shared
  avoided-question preference under owner/session locks. It never changes progress or dialogue.
  Python reads the current shared list only during preparation; turns use prepared questions
  and accepted dialogue without reloading source preferences.

- `study_guides/` — stores an owned job identity and expiry fence, queues guide generation from current database sources, validates completed learning material before persistence, and pages successful guide summaries with signed job-bound keyset cursors.

- `interviews/session_feedback.rb` — explicit completed-session coaching admission, one-time queue claims and validated result acceptance. Like `CurrentPromptWork`, exposes a cohesive request/claim/apply interface shared by thin GraphQL/internal/result adapters; the queue carries identities, not dialogue.

- `summary_generation/` — reference-only missing-summary commands, source identity/hash freshness, cited-result validation and replay-safe reviewed acceptance/discard. Python reads owned evidence directly; no source text is stored in task input.
