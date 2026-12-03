# Spoken interview provider accounting

Rails owns admission and durable usage. The Python audio adapters make one bounded HTTP
request per admitted observation. They never write domain data, change dialogue text,
choose a different model, retry implicitly, or enable a real runtime. Fake sessions still
use their offline executor. No paid requests are needed to test these adapters.

## Provider contracts and rates

Verified 21 October 2026 against official sources:

| Stage | Wire contract | Cost normalization |
| --- | --- | --- |
| Transcription | Multipart `/v1/audio/transcriptions`, `gpt-transcribe`, file name/content type matching validated bytes, `response_format=json`. Validate `text`, optional `languages`, and `usage.type=duration` with positive finite `seconds`. | US$0.0045/minute = 75 microdollars/second; round upward to integer microdollars. Duration is also retained as upward-rounded milliseconds. |
| Live transcription | Server WebSocket `/v1/realtime?intent=transcription`, fixed `gpt-transcribe` with `language="en"`, transcription session, PCM16 mono 24 kHz, explicit commit. A Rails-owned pre-answer capture admits one connection before provider dispatch; the AI service names the model when it redeems the capture, and Rails keeps it on the task. | US$0.0045/minute = 75 microdollars/second, reserved as 9,000 microdollars for 120 seconds. Only a valid provider duration receipt establishes actual cost; absent or unsupported usage stays unknown. A redemption that names no model comes from an AI service on the earlier code, which used `gpt-live-transcribe`: Rails reserves 34,000 microdollars and records its usage under that model at the price it reports (US$0.017/minute). |
| Speech | JSON `/v1/audio/speech`, `gpt-4o-mini-tts`, `voice=marin`, exact saved `input`, `response_format=wav`, `stream_format=sse`. Concatenate base64 `speech.audio.delta.audio`; require exactly one terminal `speech.audio.done.usage`. | Text input US$0.60/million tokens, generated audio US$12/million tokens = 0.60 and 12 microdollars/token. Require integer positive input/output/total tokens and matching total; round total cost upward. |

Sources: [transcription model/rate](https://developers.openai.com/api/docs/models/gpt-transcribe),
[transcription API](https://developers.openai.com/api/reference/resources/audio/subresources/transcriptions/methods/create),
[speech API](https://developers.openai.com/api/reference/resources/audio/subresources/speech/methods/create),
[speech model/rates](https://developers.openai.com/api/docs/models/gpt-4o-mini-tts), and
[official OpenAI SSE schema](https://github.com/openai/openai-dotnet/blob/main/specification/base/typespec/audio/models.tsp).
The SSE schema defines base64 audio deltas and terminal input/output/total token counters;
the adapter uses this wire contract without using that SDK. Audio-file length is not a
substitute for reported billed audio tokens. Unsupported/missing usage is unknown.

Live protocol and price were checked on 22 October 2026 against the [official transcription guide](https://developers.openai.com/api/docs/guides/realtime-transcription)
and [pricing](https://developers.openai.com/api/docs/pricing). Live captures have separate
task and observation identities because an answer turn requires a sealed recording and
does not exist while the candidate is speaking. Admission persists an unknown-usage marker
before the socket opens. Disconnect, cancellation, rejected final text and missing receipts
retain that evidence; a late actual receipt may reconcile it without accepting late text.
Browser recognition skips a transcription provider dispatch when finalized text is saved
with the submitted turn. See [answer modes](../interview-transcription.md) for fallback and
device checks. No account-level paid live-model verification is implied by offline tests.

Blank transcripts and `languages=[]` produce `unusable_audio`, retaining any known cost.
The latter is the documented evidence that no language was reliably detected; it is not a
complete noise detector. Other invalid transcripts never become accepted answers.
Generated speech must fully decode within 10 MiB and 120 seconds. A malformed/truncated
stream, excess response, provider error, cancellation or missing usage retains unknown
cost. Known terminal usage survives a later generated-audio validation failure.

The speech reader finishes at a complete, validated `speech.audio.done` event rather
than waiting for the HTTP connection to close. The [audio event reference](https://platform.openai.com/docs/api-reference/audio)
defines that event as synthesis complete with all audio streamed. Arbitrary network
chunks, CRLF and multiline SSE fields are handled before recognition; all complete events
received in the terminal chunk still undergo the existing malformed/trailing-event
validation. The response byte cap and 40-second total/30-second inactivity bounds remain.

Audio request failures emit content-free diagnostics to the runtime log: endpoint,
header/body phase, HTTP status when available, exception class, received byte count and
elapsed time. Request/response bodies, headers, request IDs, credentials and exception
messages are omitted. These fields distinguish a timeout waiting for headers from a
timeout while receiving audio; a 30-second failure alone does not establish its phase.

The chosen speech model is deprecated; official
[deprecations](https://developers.openai.com/api/docs/deprecations) list retirement on
6 January 2027. This increment preserves the agreed model. Availability and quality still
need account-level paid checks; no silent replacement is permitted.

## Verification ledger (no global stop)

Every paid provider call records a conservative estimate in `InterviewVerificationReservation`
and is reconciled with actual usage when reliable usage arrives. This ledger is bookkeeping
only. It never blocks a call because another call is unresolved, failed, or because the
total is large. One failed or unreported call (a dropped transcription stream, a lost
receipt) must not stop interviews for everyone. Only a model with no registered price is
refused. Per-user allowances and the resource, attempt and concurrency limits still apply.

The 250,000-microdollar speech estimate is local bookkeeping, not money reserved with
OpenAI, a confirmed charge or a card hold. Unknown estimates stay recorded without being
assigned zero or deleted.

### Development-only unmetered local testing

The real browser-QA overlay sets `INTERVIEW_LOCAL_TESTING_UNMETERED=true`. Only Rails
development honors it. This mode also skips the plan, daily spend cap and interview hourly
allowance gates. It retains the ledger, preregistered provider identities, pricing allowlist,
all estimates, actual reconciliation, owner scoping, lease fences and resource/attempt limits.

Estimates are conservative and actual charges are reconciled. They are not a
provider-side billing guarantee. The speech API exposes no documented hard
output-token cap; input text limits, download byte limits and timeouts do not prove a
maximum charge. An actual charge may exceed its estimate.

Rails uses server-owned reservation policies, never caller-provided prices:

- gpt-transcribe: 9,000 microdollars (120 seconds at the documented rate).
- gpt-4o-mini-tts: 250,000 microdollars (US$0.25), a deliberately generous **estimate** for
  at most 4,000 saved characters, not a documented maximum.
- Jev screening: 10,000 microdollars (US$0.01); Nano safety fallback and Luna interviewer:
  50,000 microdollars each (US$0.05). These deliberately generous token estimates cover
  bounded prompts, with OpenAI output capped at 1,024 tokens for dialogue/screening or
  4,096 for the complete preparation plan per concrete request.
  They are estimates rather than hard provider ceilings; actual usage is reconciled.
- gpt-realtime-2.1-mini (`live_conversation`): 2,000,000 microdollars per live connection (see
  [live interviews](#live-interviews)).
- All other stage/model/provider combinations fail closed. No generative fallback or
  configurable pricing is enabled by this policy.

`InterviewVerificationReservation` is an anonymous permanent ledger with no cascading
owner/session association. It survives expiry, deletion, process restarts and retries.
Each observation retains its reserved amount and nullable actual charge. There is one
allowance across all owners in the configured verification database, not one per user,
process, session, container, or test runner. Do not create another paid verification
database or reset its volume to renew this allowance.

Admission locks owner → interview → questions → operation/task, then takes a fixed
transaction-scoped PostgreSQL advisory lock for the verification ledger. All admission
and known-cost reconciliation use that final lock. The transaction includes registration
and the unfinished usage marker; no provider I/O runs under database locks. Existing
user allowance applies when enabled; resource and operation/attempt caps always apply.

A crash, lost receipt or unknown/error report leaves that reservation unresolved. It
stays on the ledger and does not block other calls. Once reliable late usage arrives, Rails
reconciles that observation exactly once. Execution-completion summaries cannot release
provider reservations or charge them again. Conflicting known reports fail; repeated
matching reports and later unknown reports do not change known totals. Shared queued-task
finalized-report behavior is unchanged.

A lost registration response sends no provider request but leaves an
unresolved reservation on the ledger. Recover only by reconciling reliable provider evidence through
the original scoped observation callback. If the owning operation/account was deleted,
that callback is unavailable: an operator must verify the provider receipt and reconcile
the original observation with `Interviews::VerificationBudget.reconcile` inside an explicit
`ApplicationRecord.transaction` in the Rails console. Verified evidence that no dispatch
occurred may establish actual zero; this operator path permits zero, while automatic
real-provider usage reports continue to reject it as an unsafe fallback. Do not create an automatic release,
a public reconciliation endpoint, or an inferred zero charge. The helper requires an open
transaction so its transaction-scoped advisory lock remains held until the update commits.
If reliable evidence is unavailable, keep the actual cost unknown. Never delete
ledger rows. Old fake QA data remain retained offline.

## Live interviews

The live interviewer (`ai-live`) talks to OpenAI's realtime API through LiveKit Agents, not
through these HTTP adapters, so its accounting follows the live transcription capture's shape
(one task and observation per admitted connection) rather than operation-scoped provider
attempts:

- **Admission.** When the agent first claims a live connection, Rails
  (`Interviews::LiveConversationBill.open`) creates one `interview_live_conversation` AI task
  (sharing the interview's hourly admission like other interview child tasks), one observation
  ID stored on the connection, its `InterviewVerificationReservation` under the stage
  `live_conversation`, provider `openai`, model `gpt-realtime-2.1-mini` (2,000,000
  microdollars, a deliberately generous US$2.00 estimate for 25 counted minutes of audio plus
  input transcription, not a provider ceiling), and an unfinished usage report for that
  observation. The hidden daily spend cap is not checked there: the hidden live budget (counted from these
  same live costs) is a live session's limit, and live costs are left out of the daily cap total (`AiUsage::DailySpend`).
  The task stays queued while the connection is open but runs no work, so it never takes one of
  the interview's in-flight operation slots.
- **Usage.** Each heartbeat carries priced deltas, at most one per model:
  `gpt-realtime-2.1-mini` (`input_tokens`, `cached_input_tokens`, `output_tokens`,
  `cost_microdollars`) and `gpt-transcribe` (`audio_milliseconds`, `cost_microdollars`, or
  token counts with no cost), and the turn decider's `gpt-6-luna` (`input_tokens`,
  `cached_input_tokens`, `output_tokens`, `cost_microdollars`; no cost once any decider run
  failed or timed out, because a cut-off request may still have been billed with no usage we can
  see). Rails also accepts the live agent's earlier transcription model,
  `gpt-live-transcribe`, priced by the agent that reports it, so a worker still on older code
  during a deploy is not refused. Rails adds them to the report's running entries (stage
  `live_conversation`, one entry per model), which moves the task's known totals, so cost
  reports include a running interview. Heartbeats apply once per sequence. A
  delta without a price leaves that model's cost unknown for the rest of the connection. The
  model names are fixed in the AI service, not settings; a heartbeat naming any other model is
  refused with the code `unknown_usage_model` and logged as an error on both sides.
- **Prices.** The AI service prices from LiveKit Agents 1.9's running `AgentSession.usage`
  (`LLMModelUsage` with audio, text and cached-read token splits; `STTModelUsage` with audio
  seconds for the realtime session's input transcription). Per million tokens:
  audio input US$10.00, cached audio input US$0.30, audio output US$20.00, text input US$0.60,
  cached text input US$0.06, text output US$2.40 (`llm/model_prices.py`). These are OpenAI's
  standard rates (checked 2026-11-28). The agent calls OpenAI directly with the AI service's key,
  so LiveKit Inference's per-minute rates do not apply. Transcription uses the
  `gpt-transcribe` rate (US$0.0045/minute, 75 microdollars per second rounded up per heartbeat
  delta, `TRANSCRIPTION_MICRODOLLARS_PER_MINUTE` in `live_interviews/settings.py`); token-billed
  transcription stays unknown. The turn decider runs outside LiveKit, so the agent adds up each
  Pydantic AI run's usage itself (`LiveDeciderUsage` in `live_interviews/usage.py`) and prices it
  per run with the ordinary `gpt-6-luna` rates (about US$0.00012 a decision in the eval, under one
  cent an interview). A run that failed or timed out reports no usage but may still be billed, so
  it is priced as a costly run (8,000 input and 400 output tokens, `FAILED_RUN_USAGE`, or the
  priciest run so far), never left unknown: an unknown entry makes the live limit count the whole
  session at its per-second rate (`UNPRICED_MICRODOLLARS_PER_SECOND`), and one timed-out decision
  once counted a US$0.33 interview as US$0.81.
- **Deploys.** The decider entry needs a Rails that knows the model, so Rails and `ai-live`
  ship in the same release. A Rails still on the earlier code refuses the whole heartbeat with
  `unknown_usage_model` (it does not just leave the bill unknown): its seconds and usage are
  carried to the next heartbeat, so a connection that outlives the overlap reports them once
  Rails is updated, but one that only meets the old Rails sends no applied heartbeat and is
  ended by recovery. `infra/compose/restart-changed-services.sh` already brings `api` up before
  it starts the new `ai-live`, so a release with both never pairs a new agent with an old Rails.
- **Closing.** `FinishLiveService` finalizes the report. It is known (and the reservation is
  reconciled with the total) only when the agent names its final heartbeat (`final_sequence`)
  and that was the last sequence applied, and every entry has a cost. Otherwise (the owner's
  End interview without the agent, a lost final heartbeat, later recovery) it stays unknown on
  the ledger and in `rake ai_usage:unresolved`.

## Accounted reasoning and screening

The real turn executor reuses the fake executor's validated storage, transcript limits,
masked prompt assembly, bounded input integrity and acceptance callback. Preparation and real turns use no injection classifiers or source approval callbacks.
It injects real transcription and a fresh single-run Pydantic AI interviewer. Public real
admission and runtime startup require explicit development enablement. The
[real QA guide](../interview-real-qa.md) uses the retained paid ledger. Rails still
chooses progression and creates speech work only from accepted saved text.

Every concrete Pydantic AI model request runs through `InterviewModel` and `ProviderCalls`,
below output validation. Retries and the tool-return request each need a fresh durable
reservation. Known usage is saved before Pydantic validates output. Zero/missing usage or
an unexpected response model remains unknown and stops processing. Only the exact approved
model name (optionally provider-prefixed) is priced; unverified snapshot aliases fail closed.
The existing pure worker price helper normalizes token usage, including cached tokens.
Library-informed preparation shares the interviewer stage. `INTERVIEW_PREPARATION_MODEL` picks its
model from Luna (default, US$0.05 reservation estimate) or Terra (US$0.15, covering the
120,000-character prompt cap at one token per character plus 4,096 output tokens). `INTERVIEW_DIALOGUE_MODEL` independently picks
the dialogue model from the same two, under the same estimates. Settings reject any other value
at startup. The saved `execution_config.interviewer_model` still names Luna whichever is chosen
because a database constraint fixes it; provider observations record the actual model. Each concrete request still needs its own
durable observation.
Only preparation reasoning raises the bounded output cap to 4,096 tokens to fit the role
and all nine questions. Ordinary interview dialogue and Nano screening remain at 1,024.
The cumulative verification allowance is unchanged.
Actual usage is reconciled as before.

Full prepared sessions share one hourly admission, while preparation, every turn and every
speech retain separate task/attempt/provider bills. The current hourly default is 30;
session grouping does not itself bypass interview allowances. Local unmetered QA explicitly
skips spend/start enforcement, while concurrency and this permanent ledger remain intact.
General AI allowances exclude spoken interview work;
its actual bills and unknown markers remain intact in the same durable accounting tables. See [session accounting](interview-sessions.md#http-execution-accounting)
for ownership checks, finite submission limits and task-month attribution.

The interview wrapper explicitly requests Standard (`service_tier: "default"`) pricing.
Luna and Terra use implicit [prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching)
pinned to the 30-minute lifetime (`prompt_cache_options: {"mode": "implicit", "ttl": "30m"}`),
the same policy as queued tasks, chat and every other Luna/Terra request
(`priced_cache_settings` in `llm/model_prices.py`). The pinned Pydantic mapper preserves total
write tokens but drops the 30-minute/12-hour split, so the request fixes the lifetime and every
write is priced at the 30-minute `cache_write` rate. OpenAI's `input_tokens` already includes
cached reads and writes: the price helper bills `input - reads - writes` at the input rate, reads
at the cached rate and writes at the write rate, and rejects counts where reads plus writes exceed
input (usage then stays unknown). The receipt sent to Rails carries `cached_input_tokens`,
`cache_write_tokens` and the total `cost_microdollars`, which already includes the writes.
Nano keeps its default caching behavior.

The feature supports Luna's and Terra's Standard short-context rates only. If reported input exceeds
272,000 tokens, its observation remains unknown instead of applying an unsupported rate.
The [model contract](https://developers.openai.com/api/docs/models/gpt-6-luna) applies
higher rates above that boundary. The existing character-bound prompt checks are not a
token-count guarantee; this post-response guard preserves truthful accounting and the
unknown-cost record, rather than promising a provider-side maximum bill.

Verified 21 October 2026: [Luna](https://developers.openai.com/api/docs/models/gpt-6-luna)
is US$0.10/0.01/0.50 per million input/cached/output tokens; [Nano](https://developers.openai.com/api/docs/models/gpt-5-nano)
is US$0.05/0.005/0.40. Verified 2 November 2026: [Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra)
is US$1.00/0.05/5.00, with 30-minute cache writes at US$1.25. [Jev 1.13](https://docs.typesafe.ai/models) is US$0.042/million
input tokens with free output. Standard default service tier is used. The pinned SDK
source (`typesafe_sdk.AsyncTypeSafeClient`, `pydantic_ai.providers.typesafe`) supports
`RetryPolicy(max_retries=0)`; OpenAI uses `AsyncOpenAI(max_retries=0)`. Both transports
also disable retries and environment proxy configuration. No provider request runs at import.

Required transcripts and unknown user/tool history use the repository's shared Jev policy
and official InputGuardrail. Missing TypeSafe credentials fail closed. After an attempted
Jev failure the shared Nano fallback is still selected, but it too must pass fresh Rails
admission: an unresolved Jev charge blocks it. Known input/output usage from an invalid
classifier result can be reconciled before that fallback. A failed classifier cannot become
an assumed zero charge to permit more spending. The interviewer never silently substitutes
another generative model.

`python -m evals.run_spoken_interviewer_evals` checks synthetic dataset/schema/evaluator
wiring offline only. Its deterministic label scores do not demonstrate model quality.
Paid quality evaluation needs a later runner using the admitted execution boundary and remains deferred.

The pinned Pydantic AI 2.53.0 TypeSafe `DecisionModel.request` can send route and field
requests separately for more complex agents. This path is deliberately limited to the
existing safety agent's one structured output containing two boolean fields, with no
function tools. Its single-output branch executes exactly one `_decide`; a successful
real-SDK mocked-transport regression proves one HTTP request per observation. Widening
that classifier's schema or adding tools requires revisiting accounting at the wire seam.
