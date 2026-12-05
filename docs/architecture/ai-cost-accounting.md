# Per-user AI cost accounting

`AiUsage::DailySpend` adds a user's known costs for today (UTC): general AI, all
spoken-interview stages, and background career-library / saved-Q&A embeddings. The total is
checked against the user's hidden daily spend cap by `AiUsage::CheckAiTaskAllowanceService`; it is
never exposed to users. Hourly-start and in-flight limits stay separate for general AI and
interviews. Background embeddings contribute spend but create no task start or concurrency slot and
are never refused.

Unresolved task executions and embedding requests are listed by `rake ai_usage:unresolved`.
Known subtotals remain available; neither missing usage nor missing prices are treated as free calls.
These records cover recorded requests, not historical embeddings made before their
ledger existed. Paid quality evaluations and infrastructure costs are separate.

## Provider receipts and prices

Queued Luna requests explicitly use standard service and a 30-minute cache
lifetime. Its calculator subtracts cache reads and writes from ordinary input,
then prices each category once. The pinned SDK retains total cache writes but
loses the lifetime split, so requests cannot select 12-hour writes. Unsupported
long contexts and unexpected models remain incomplete. Spoken interviews keep
their explicit no-cache mode and reject unexpected writes.

Queued receipts retain cache-write tokens and provider response IDs. Earlier Luna
receipts without write counts are marked incomplete by migration; their known
totals are preserved. A verified receipt can correct those estimates.

The Python price table and Rails embedding price file are reviewed, versioned
rates. `script/check_ai_prices.py` compares them with a freshly fetched
genai-prices catalogue without paid calls. GitHub Actions runs it weekly, on
price-related PRs, and on demand. A failed download or mismatch fails the check;
it never rewrites prices or past receipts. Use the provider's official pricing
documentation to review drift before changing either file.

Logfire trace costs (`operation.cost` on model-call spans, summed onto each trace root) come
from Pydantic AI's genai-prices integration, not from the Python price table. The AI service
refreshes that catalogue hourly when exporting traces. `telemetry/trace_prices.py` adds the
reviewed Python rates for any model the bundled or downloaded catalogue cannot find (the pinned
bundle has no Terra), so those calls are not left without a cost before the first download or
after a failed one. Models the catalogue already prices keep its entry, so nothing is counted twice.
Interview audio calls that Pydantic AI does not make (speech, recorded and streamed transcription)
and live interview sessions are priced by our own code for Rails. `telemetry/provider_costs.py`
writes that same cost in dollars as `operation.cost` (next to `provider_cost_microdollars`) on
their spans: `interview.provider_call` (from `interviews/provider_calls.py`),
`interview.transcription.stream` and `live_interview.session`. Those spans count toward the root
total too. Interview model requests also pass through `provider_calls.py`, but skip that span,
because their Pydantic AI model span already has the cost.

Each Rails embedding batch commits its own request marker on a separate database
connection before contacting OpenAI. It sends the marker UUID as
`X-Client-Request-Id`, disables SDK transport retries, and commits received usage
before vector validation or persistence. Failed jobs retry with new request IDs;
earlier bills and unknown markers survive the library transaction rolling back.
Keep at least one database connection available beyond concurrent sync workers.

Live interviews keep one `interview_live_conversation` task per room connection. Its single usage
report holds running totals for the realtime model and its input transcription, priced by the
AI service per heartbeat, so the task totals and cost reports see live costs while the interview
runs. `AiUsage::DailySpend` leaves these tasks out of the hidden daily cap total. It stays
incomplete until the agent's final heartbeat closes it; see
[provider accounting](interview-provider-accounting.md#live-interviews).

The demo voice guide keeps one `demo_guide_conversation` task per guide room connection, on the
demo user, built the same way (`Demo::GuideBill`, stage `demo_guide`, the same realtime and
transcription models). `AiUsage::DailySpend` also leaves it out (both are in
`AiTask::LIVE_BILL_TASK_TYPES`), so the guide never uses up the demo's US$0.50 cap for other AI work;
its own US$0.60 guide allowance limits it, and it counts toward the all-demo daily budget
(`AiUsage::DemoDailySpend`). Its report is known only when the agent finishes the connection itself.
When it is not, Rails also charges the unreported agent time at US$0.001 a second; that estimate is
kept on the guide connection, not in the ledger, and is added to the guide allowance, the all-demo
budget and deleted demo accounts' kept totals; see
[the demo guide](demo-guide.md#limits-and-the-bill).

## Reconcile verified receipts

Provider account-level totals cannot reliably identify an application's individual
users. Missing receipts require verified request-level evidence, not dividing an
invoice across users or rerunning a model. No admin billing key is needed for the
import below, and no provider requests are made by these commands.

List unresolved records:

```bash
docker compose run --rm api bin/rails ai_usage:unresolved
```

Prepare a JSON array from verified evidence. `record_type` is `task` for an
`ai_usage_attempts.attempt_id`, or `embedding` for an `ai_embedding_requests.id`.
Include the exact owner. `usage` replaces the entire accounting request's totals;
include all received charges for that attempt, not just a delta. References must
identify a unique provider receipt or invoice line.

```json
[
  {
    "user_id": "<account UUID>",
    "record_type": "task",
    "attempt_id": "<attempt UUID>",
    "receipt_reference": "provider-receipt-line-123",
    "usage": [{"input_tokens": 10000, "cache_write_tokens": 8000, "output_tokens": 1000, "cost_microdollars": 1700}]
  }
]
```

For local Compose, place the file at `services/api/tmp/verified-receipts.json` in the
checkout; the API container mounts that directory at `/rails/tmp`. Review a dry-run,
then apply the same file from this operator-controlled path:

```bash
docker compose run --rm -e RECEIPTS=/rails/tmp/verified-receipts.json api bin/rails ai_usage:reconcile
docker compose run --rm -e RECEIPTS=/rails/tmp/verified-receipts.json -e APPLY=true api bin/rails ai_usage:reconcile
```

The import locks owner then task/request, retains previous evidence in
`ai_usage_reconciliations`, applies only the difference to task totals, and clears
the request's incomplete marker. Identical reimports are no-ops; conflicting
receipts are rejected. Spoken verification reservations are reconciled too.
Task outcomes and the original task-creation-month attribution stay intact.
Original finalized reports cannot overwrite the verified receipt on redelivery.
The command stops at the first invalid row; rerunning the corrected file safely
skips already-applied receipts. Deploy both Rails migrations before new workers.

## Entry and task total ownership

`AiUsage::AttemptEntries.replace(attempt, entries, ai_task:)` replaces one
attempt's typed rows and applies the difference to its locked task's known totals
in one transaction. Callers hold the task lock and decide receipt finalization,
replay acceptance and reconciliation policy; they do not calculate or apply deltas.
This keeps live result delivery and verified imports on the same accounting path.
The module owns the task total fields as well as the detailed entry fields.
