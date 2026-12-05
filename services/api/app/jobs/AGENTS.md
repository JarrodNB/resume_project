# AGENTS.md — services/api/app/jobs

## Purpose

Active Job background jobs for work that must not block a request (AI tasks go over SQS
instead; see `app/workers/`). Development and production use Solid Queue on the
primary application connection; most tests use the test adapter. Both runtimes need
the dedicated jobs process. See `docs/architecture/background-jobs.md` from the root.

## Contents

- `interviews/cleanup_job.rb` — bounded scheduled expiry/content/audio maintenance;
  it never discovers executable work and uses the shared interrupted-job recovery budget.
- `interviews/recover_live_connections_job.rb` — minutely end of live interview rooms whose agent went
  quiet (no heartbeat for 150 s, or never claimed within 10 minutes); see
  `Interviews::RecoverLiveConnectionsService`.
- `demo/recover_guide_connections_job.rb` — minutely end of demo voice guide rooms whose agent went
  quiet (no heartbeat for 2 minutes, or never claimed within 5); see `Demo::RecoverGuideConnectionsService`.
- `ai_executions/prune_stream_grants_job.rb` — bounded expiry cleanup for observer grants;
  catches up remaining batches without touching durable model execution.

- `ai_executions/` — transactional dispatch and exact-lease recovery jobs, plus
  bounded framework-failure reconciliation. HTTP202 alone never completes delivery;
  stale delivery/watchdog identities cannot stop a newer execution cycle.

- `ai_tasks/republish_unpublished_tasks_job.rb` — minutely repair for AI tasks saved but never sent to SQS
  (`awaiting_queue_publish`); never touches interview HTTP work.

- `interview_prep/` — question-specific saved Q&A vector jobs; after-commit enqueue, temporary provider retries, missing-key skip, no AI-task accounting.

- `accounts/delete_unverified_accounts_job.rb` — hourly bounded removal of accounts never verified;
  see `Accounts::DeleteUnverifiedAccountsService`.
- `accounts/send_trial_ending_emails_job.rb` — daily bounded trial-ending email (once per user, skips paid users);
  see `Accounts::SendTrialEndingEmailsService`.
- `demo/delete_expired_demo_accounts_job.rb` — every 15 minutes, bounded removal of demo accounts past
  `demo_expires_at`; see `Demo::DeleteExpiredDemoAccountsService`.
- `resume_imports/purge_old_uploads_job.rb` — daily bounded purge of uploaded resume files 30 days
  after their parse finished; see `docs/architecture/privacy-and-data.md`.
- `billing/sync_subscription_job.rb` — `perform(subscription_id)` runs `Billing::SyncSubscriptionService` (default queue; retries temporary Stripe errors); enqueued by the Stripe webhook.
- `application_job.rb` — generated base class
- `account_mail_delivery_job.rb` — Devise mail via Rails/Solid Queue; private arguments,
  sanitized SMTP errors, at most three attempts. Runs through `bin/jobs`.
- `career_library/sync_library_embeddings_job.rb` — `perform(user_id)` runs
  `CareerLibrary::SyncLibraryEmbeddingsService`; enqueued only after the surrounding transaction
  commits (`enqueue_after_transaction_commit`), retries OpenAI connection errors, timeouts, 429s,
  and 5xx, and is skipped when `OPENAI_API_KEY` isn't set or the user is gone

## Local Rules

- Jobs stay thin: look up records, call a service.
- Jobs must be safe to run twice (retries and duplicate enqueues happen).
- Transactional domain-delivery jobs explicitly disable after-commit enqueue and
  enqueue inside the domain transaction. Never add a separate Solid Queue pool;
  legacy embedding/mail jobs retain their explicit after-commit behavior.
