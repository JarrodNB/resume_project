# Rails background jobs

Solid Queue runs Rails background jobs in development and production. Queue tables
live in the primary application database and share its Active Record connection
pool. This lets a domain write and its durable delivery job commit or roll back
together. The Python SQS worker and Rails `ai_results` consumer retain their existing
transports.

## Running and checking jobs

Local Compose starts `api-jobs-worker` from the same image and mounted source as the
API. Native cloud startup starts the `jobs` process after database preparation;
its log is `.native/logs/jobs.log`. Deployments must run `bundle exec ruby bin/jobs`
as a supervised process using the same release, primary database and application
configuration as Rails. The queue scheduler runs the development/production tasks
from `config/recurring.yml`.

`config/queue.yml` runs two workers on the primary database connection: one with 2 threads
only for `ai_executions` (dispatch and recovery), and one with 3 threads for `default`,
`maintenance`, and `ai_maintenance`. Slow cleanup or embedding jobs therefore cannot
delay AI execution jobs. Solid Queue cannot exclude a queue, so a job on a new queue name
needs that name added to the second worker's list or it never runs.

New queue tables are installed by the normal application migrations. Do not load
a standalone queue schema into an existing database: generated Solid Queue schemas
use destructive table creation. The old `db/queue_schema.rb` was removed; normal
application schema dumps now include the queue tables.

`python3 script/native.py check` verifies the jobs supervisor's recorded process
identity. A live supervisor does not prove successful delivery. For a delivery
problem, inspect its log and `SolidQueue::FailedExecution`, and check that ready and
scheduled jobs are making progress. Solid Queue keeps failed jobs for diagnosis;
arbitrary application failures are not automatically safe to retry.

## Transaction contract

Leave `config.solid_queue.connects_to` unset. Even a new connection declaration
pointing at `primary` creates a separate pool and breaks atomic enqueue. The shared
connection is intentional and covered by real-adapter integration tests.

For jobs that must commit with domain state, explicitly set
`self.enqueue_after_transaction_commit = false`, enqueue inside the domain
transaction, and propagate an enqueue failure so the domain transaction rolls back.
If an enqueue API returns a failed job instead of raising, check that result before
committing. Do not replace this with a best-effort after-commit callback or an
external queue publication.

Existing embedding and account-email jobs deliberately enqueue after commit and
retain their current settings and bounded retry policies. Most specs keep the test
adapter; the queue persistence specs explicitly use the real adapter against the
isolated test database.

## Recurring account jobs

`Accounts::SendTrialEndingEmailsJob` (`maintenance` queue) runs daily at 9:10am UTC and
emails users whose free trial ends within the next 36 hours. The window is longer than the
"tomorrow" in the email so a daily run can never skip someone. Only confirmed users with no
paid subscription are included (a spend-cap override does not exclude anyone). Each user is
claimed with a conditional update of `users.trial_ending_email_sent_at` before the mail is
queued, so reruns and overlapping runs send at most one email; if queuing fails the claim is
released so the next run retries. The job retries temporary mail enqueue failures every five
minutes, for up to 12 attempts, without duplicating reminders already queued. The mail goes
through `AccountMailer#trial_ending` and `AccountMailDeliveryJob`. `Accounts::DeleteUnverifiedAccountsJob` is the hourly sibling.

## Interactive AI delivery and recovery

Interactive AI execution uses one shared Python runner. Rails first commits an
operation and its fallback job, then sends an immediate bounded HTTP nudge. The
normal path starts without waiting for a queue worker. HTTP202 only means the
process received that nudge; the fallback job completes only after Rails observes
a terminal result or a current claim with an atomically saved recovery job.

The authenticated fixed-origin nudge returns `:accepted` for HTTP202 and `:busy`
only for the runtime's explicit HTTP503 `{"error":"busy"}` response. Busy delivery
requeues the same job after one second while the owner remains eligible; existing
expiry, abandonment and delivery identity checks end that wait. It creates no claim
or usage attempt before a slot is available. Transport failures, malformed replies
and accepted nudges without a durable claim retain the separate thirty-retry budget;
capacity waits neither consume nor reset that budget.

Claim and renewal transactions save exact attempt/generation/deadline watchdogs.
Old delivery IDs and watchdogs cannot terminate newer work. Early current
watchdogs are rearmed; expired current watchdogs use the existing domain retry
policy. A lost claim reply never authorizes Python to invent or replay that claim.

Known idempotent AI jobs have bounded retries for explicit database-availability
errors. Solid Queue does not retry killed workers automatically: its process-death
hook, supervisor startup and recurring maintenance reconcile only failed queue
records for these job classes. `AiJobRecovery` preserves the three-recovery budget
when manual queue retry resets Active Job counters. Exhaustion remains inspectable
and marks only the matching current delivery/expired lease failed; accepted dialogue
and usage identities are retained. Programmer errors are not blindly retried.
Queue processes heartbeat every five seconds and are considered dead after thirty;
the standard thirty-second pruning cadence can add another interval to detection.

Run the offline local transport probe from the AI project with
`python -m scripts.execution_latency_probe --samples 50 --concurrency 4`.
It measures actual loopback HTTP receipt/execution-start overhead with a synthetic
adapter and no queue/model calls; it excludes Rails commits, screening and provider
latency. A runner builds a Redis client only when an opted-in adapter (chat, or interview answer
turns) is present and `AI_STREAM_REDIS_URL` is set; see [AI output streaming](ai-streaming.md).

## Moving an existing production queue safely

This change does not copy or delete an old separate production queue. Before
deploying it to an installation that has one:

1. Pause job-producing application writes and scheduled producers. Keep the old
   release and its old queue connection available.
2. Drain that queue with the old release. Start its supervisor with
   `SOLID_QUEUE_SKIP_RECURRING=true` so it does not keep creating maintenance jobs.
   Account for ready, scheduled, blocked and claimed jobs. Resolve retained failed
   jobs explicitly; do not discard them to make the queue appear empty. A delayed
   job must be allowed to execute at its intended time or transferred with its
   serialized payload and schedule using a separately reviewed migration.
3. Stop the old workers after no unfinished work remains, and retain a backup of
   their database. Do not let old and new releases accept writes concurrently.
4. Apply normal migrations to the primary database, deploy the new release with
   no separate Solid Queue connection, and start its supervised jobs process.
   Verify queue/domain pool identity and a bounded provider-free delivery check
   before resuming producers.

Jobs still pending in the old `api_production_queue` database are not migrated and
are orphaned once the new release runs, so drain it before deploying.

If the old queue cannot be drained, stop the rollout and prepare an explicit
transfer plan; removing its database or silently changing connections loses work.
Rollback also requires draining/transferring new primary-queue work before restoring
an old release that only reads the separate queue.

## Interview cutover and maintenance

Every interview operation and retry commits its fallback job with domain state, then
uses the same immediate start interface as preparation. Claims and renewals commit
exact-operation watchdogs. There is no Python discovery or cleanup timer.
`Interviews::CleanupJob` runs every minute and retains expiry, deletion retries and
key-only tombstone reaping. Its interrupted queue jobs share the capped process-death
recovery policy; after exhaustion, the next scheduled maintenance run remains available.

`Interviews::RecoverLiveConnectionsJob` also runs every minute on the `maintenance` queue. It
ends live interview connections whose agent went quiet (no heartbeat for 150 seconds, or a
joined room never claimed within 10 minutes), finishing them as `disconnected` or `failed`
through `Interviews::FinishLiveService`. It re-checks under row locks, so it is safe to run twice
and to race a late agent heartbeat. See
[live interview recovery](interview-sessions.md#dropped-connections-rejoin-and-recovery).
`Demo::RecoverGuideConnectionsJob` does the same every minute for the demo voice guide's rooms
(no heartbeat for 2 minutes, or never claimed within 5 minutes), through `Demo::FinishGuideService`;
see [the demo guide](demo-guide.md#rails-details).

After migrations and before retiring the old runtime, run
`bin/rails interviews:adopt_delivery`. It adopts only legacy pending/running operations
missing delivery/watchdog identities, preserves their attempts and ledger, and enqueues
without an immediate HTTP nudge. The task is idempotent and is attached to normal
`db:prepare` startup used by native/Compose setups. Deployments using another migration
entrypoint must invoke it explicitly. It is never a recurring runnable-operation scan.
