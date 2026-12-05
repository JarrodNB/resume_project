# Demo guide

A guided demo of Careerdrafter for people who follow the link on Jarrod's resume. The
visitor gets a temporary demo account filled with Maya Okafor's made-up data, and (from
phase 2) a voice guide walks them through the real app, moves the UI as it talks, runs
real AI work and answers questions out loud.

The link is only shared on resumes, so traffic is small: recruiters and hiring managers.
Limits exist to stop a leaked link from running up cost, not to serve a crowd.

## Phases

1. **Demo links and demo accounts** (this doc's contract below). A click-through demo
   with no guide: the link signs the visitor in to a fresh account holding Maya's data.
2. **Voice guide.** A second LiveKit agent (`careerdrafter-demo-guide`), run by its own
   `ai-demo-guide` worker from the `services/ai` image on the existing LiveKit Cloud project, using the same realtime model as live
   interviews. Its UI tools reach the browser through LiveKit RPC: go to an allowed page,
   highlight an allowed `data-tour` element, and describe what is on screen as a short
   sentence. Product answers come from a short fact sheet built from `PRODUCT.md`.
   Code keeps the tour's place (library, saved job, tailoring, interview, wrap-up); the
   model leads the talk, like the live interviewer.
3. **Real AI work and limits** ([phase 3 contract](#phase-3-contract-real-ai-work)). The
   guide opens the page and points at the real button; the visitor's click starts the work
   (tailoring, a turn-based interview) as the demo user, so it runs through the normal
   queues, AI service, Logfire traces and cost accounting. The interview stop uses a
   turn-based interview answered through its typed text box, so the guide keeps the only
   microphone. The spend caps exist from phase 1 and the guide's time and spend limits from
   phase 2. Evals check navigation and that answers match the fact sheet.
4. **Polish.** Captions, pause and take-over, and a visit list per link.

## Phase 1 contract

### Demo links

A `DemoInvite` row is one shareable link, `/demo/<code>`. Codes are lowercase slugs
with a random suffix (`acme-2026-k7f3x2`) so each resume or application can get its own,
visits can be counted, and a code can't be guessed from the company name on a resume.
Each has a label, an `active` switch, an optional expiry and a cap on demo accounts it
may create per UTC day (default 5). All links together may create at most
`DEMO_ACCOUNTS_PER_DAY` demo accounts per UTC day (default 30). Operators create and turn
links off with rake tasks; there is no admin UI. Links are data, not environment switches.

```bash
bin/rails "demo:create_invite[acme-2026,Resume sent to Acme]"         # adds a 6-character base36 suffix; prints the code and path
                                                                      # optional 3rd/4th args: daily cap, expiry date (UTC)
bin/rails demo:list_invites                                           # code, status, label, visits, last visit
bin/rails "demo:deactivate_invite[acme-2026-k7f3x2]"
```

`visits_count` and `last_visited_at` count demo accounts the link started.

### Starting a demo

`POST /auth/demo` with `{ "code": "<code>" }` and the usual `X-CSRF-Token` header.

- Success: the same JSON shape as sign-in (safe user fields, fresh `csrfToken`,
  `taskOutcomeCursor`) and the browser is signed in to a new demo account. The visit
  is counted on the link.
- Unknown, inactive or expired code, the link's daily account cap reached, or the daily cap
  across all links reached: `404` with `{ "error": "demo_link_unavailable" }`. The browser shows one message for all of
  these; it does not reveal which.
- Too many requests from one address (more than 10 an hour): the existing Rack::Attack JSON `429`.
- An already signed-in browser is signed out of its old account first; a demo never
  touches a real account.

In the web app, the `/demo/<code>` page sends at most one automatic `POST /auth/demo` per page
load; a retry needs a click. A browser signed in to a real account sees an "Open the demo?"
confirmation first. When a demo session ends, the sign-in page shows "Your demo has ended".

### Demo accounts

A demo account is a normal confirmed `User` with `demo_expires_at` set (24 hours after
creation) and a reference to the link that made it (`demo_invite_id`, nulled if the link
row is deleted). `Demo::StartDemoService` creates it under one transaction-level advisory
lock shared by every demo start, so both daily caps hold when visits arrive together, on one
link or many. Demo traffic is small, so serializing the starts costs nothing noticeable.
Because it is a normal user, every existing scope and cost record applies; its AI limits
differ as described below. It has a placeholder sign-in
email (`demo-<uuid>@demo.careerdrafter.invalid`) and a random password nobody knows, so it
can only be reached through its browser session.

Its free trial ends when the demo does. Its AI spend is kept apart from real users':

- **Per demo:** one hidden cap over the demo's whole 24 hours, not per UTC day, so a demo
  running across midnight gets no second allowance (`DEMO_ACCOUNT_AI_SPEND_CAP_USD`, default
  US$0.50).
- **All demos:** one hidden daily budget across every demo account
  (`DEMO_DAILY_AI_BUDGET_USD`, default US$3 per UTC day, `AiUsage::DemoDailySpend`). Demo spend
  never counts toward the site-wide trial budget, so demo visits can't pause AI for real trial
  users, and real users' spend never counts toward the demo budget. Deleted demo accounts'
  spend stays counted through `DeletedAccountAiSpend.demo`.
- **No live interviews.** Demo accounts get no live (voice) interview budget, because the voice
  guide will own the microphone; the refusal says to start a turn-based interview, which works
  normally.

Reaching any spend cap, or a plan-ended check, gives demo accounts one plain message, "This
demo has reached its AI limit for now.", with no trial or subscription wording (the refusal
codes are unchanged). With the default caps, the most
demos can spend in one day is about US$3, and at most 30 demo accounts a day can be made.

On creation Rails copies Maya Okafor's made-up data into it: profile, career library
(experiences, projects, education, skills, career contexts) and a few saved jobs with
their postings, matching the landing page's worked example (`apps/landing/src/workedExample.ts`).
The sample data lives in one Rails file (`services/api/app/services/demo/maya_sample_data.rb`),
labeled as made up, and `Demo::CopySampleDataService` saves it through the same library, profile
and job services real users use. Embedding sync runs as for any library change. The sample
text is ours, so every screenable field is saved as already screened. The jobs are saved as
structured jobs (no parse task), on the job map as saved, applied and interviewing. The landing
page's open gap ("Presents findings to senior leaders") is left unanswered for the demo to
fill in. Nothing AI-produced is pre-built; the visitor (or guide) runs that live.

Demo accounts cannot change their email or password, start billing checkout, or receive
email. The services refuse with a clear message (`Accounts::ChangePasswordService`,
`Billing::StartCheckoutService`, `Billing::StartPortalService`); there is no email-change path
for anyone. Devise mail is dropped in `User#send_devise_notification`, password reset requests
answer as for an unknown address, and trial-ending emails skip demo accounts. Safe user fields include `demoExpiresAt` (ISO time, or null for real accounts) so
the web app can show a demo banner and hide account-security and billing links.

### Cleanup

A demo account stops authenticating the moment `demo_expires_at` passes
(`User#active_for_authentication?` is false, with the inactive message "This demo has ended."),
even before cleanup deletes it. The shared session check signs the browser out, so
`GET /auth/session` returns `user: null`, GraphQL answers 401 and live connections close.

A recurring Rails job (`Demo::DeleteExpiredDemoAccountsJob`, every 15 minutes) deletes demo
accounts whose `demo_expires_at` has passed, through the same `user.destroy!` as account
deletion so AI spend totals are kept. It works in batches of 200 in id order; after a full
batch it queues itself to continue after that batch's last id, so an account that fails to
delete is passed over (and retried by the next scheduled run) instead of blocking the rest.
Each account is rechecked under its row lock, so the job is safe to run twice.

## Phase 2 contract: the voice guide

A demo visitor can start a spoken guided tour. A voice agent joins a LiveKit room with them,
talks them through the app, moves the app's UI while it talks, and answers spoken questions.
It is built like live interviews (LiveKit Cloud room, a LiveKit Agents worker, OpenAI's
realtime model, Rails as the source of truth for connections, limits and cost) but is its own
small feature: it shares the patterns and the pricing, not the interview records.

Phase 2 shows the app; it does not start AI work. Phase 3 adds real AI work (below).

### Joining (browser → Rails, GraphQL)

- `joinDemoGuide` (no arguments) → `{ livekitUrl, token, connectionId }`. Only demo accounts
  may call it; anyone else gets code `DEMO_ONLY`. It creates or reuses the user's one open
  `DemoGuideConnection` (a rejoin of the open room is allowed). It refuses a new room when the
  account's guide allowance is low or it has already opened 5 rooms (code `DEMO_GUIDE_LIMIT`,
  message "The guided tour isn't available right now."), including when the all-demo daily budget
  is spent.
- The token is a ten-minute LiveKit token signed with `LIVEKIT_API_KEY`/`LIVEKIT_API_SECRET`,
  room `demo-guide-<connection id>-<random>`, participant identity `demo-visitor-<user id>`,
  and a dispatch of agent `careerdrafter-demo-guide` with metadata holding only
  `demo_guide_connection_id`. Rails makes no LiveKit API call.
- `endDemoGuide(connectionId)` ends the visitor's open connection; safe to repeat.

### The agent (Python → Rails, internal HTTP)

Same service authentication as the live interview internal endpoints. Each is safe to repeat.

| Step | Endpoint | Body → answer |
| --- | --- | --- |
| Take the dispatched job | `POST /internal/demo_guide/connections/:id/claim` | `{ room_name }` → `{ seconds_left, heartbeat_sequence }` (an agent taking over continues from `heartbeat_sequence`) |
| Count time and usage | `.../heartbeat` (about every 30 s) | `{ sequence, billed_seconds_delta, usage }` (same usage entry shape and models as the live interview heartbeat) → `{ action: "continue" \| "wrap_up", reason? }` |
| Record tour progress | `.../tour_stop` | `{ stop }` → `{}` |
| End the connection | `.../finish` | `{ reason, final_sequence }` → `{}` (`final_sequence` is the sequence of the agent's last heartbeat; the bill is known only when it matches the last one applied) |

A claim requires the same room, an open connection and an unexpired demo account. A quiet
connection (no heartbeat for 2 minutes) is ended by a Rails job, like live interviews.

Limits: 15 counted minutes per connection; US$0.60 of guide spend over the demo account's life;
guide spend also counts toward the all-demo daily budget. Guide spend is recorded as an AI task
(`demo_guide_conversation`) priced from the heartbeat usage, like the live interview bill, so
cost reports and the demo budget see it. When a heartbeat answers `wrap_up`, the guide says a
short goodbye and finishes.

### Rails details

These fill in the tables above; they do not change their shape.

- GraphQL follows the app's mutation pattern: `joinDemoGuide(input: {})` and
  `endDemoGuide(input: { connectionId })`, each with `errors` and `errorCode`. `endDemoGuide`
  answers `ended: true`; a real account gets `DEMO_ONLY`, and another visitor's connection is
  "Record not found". When LiveKit is not configured, `joinDemoGuide` gives the same "isn't
  available" message with no code.
- `DemoGuideConnection` (`Demo::JoinGuideService` and the other `Demo::*Guide*` services) keeps
  status (`authorized`, `connected`, `ended`), room name, claim and heartbeat times, heartbeat
  sequence, counted seconds, the last tour stop, the end reason and the bill's AI task. It is
  deleted with its user, so demo cleanup removes it.
- Agent answers: success is `200`. A refusal is `409` with `errors`; when the connection has
  ended or the demo has expired it also has `code: "connection_ended"`, which means leave. A
  malformed body is `422` with `code: "invalid_request"`. A stale heartbeat sequence is a plain
  `409`; a repeat of the latest one replays its answer. Usage for any model other than the realtime
  model and `gpt-transcribe` is `409` with `code: "unknown_usage_model"`. Heartbeats and `tour_stop`
  need a claimed connection first. `finish` on an ended connection answers `200 {}`.
- Finish reasons: `completed`, `visitor_left`, `idle`, `time_limit`, `allowance`, `failed`
  and `ended_by_visitor` from the agent (`ended_by_visitor` when the visitor asks it to stop early);
  `ended_by_visitor` also from the End button; `disconnected` and `failed` from recovery; `allowance`
  also from a claim refused because the allowance is already spent. A `finish` without
  `final_sequence` is accepted, but its bill is then not known.
- A claim answers the connection's last applied `heartbeat_sequence` (0 before any heartbeat). A
  second claim of a connected room is a takeover: the new agent's heartbeats continue after that
  sequence, and the earlier agent's unreported time is charged (below). A first claim once the guide
  allowance or the all-demo daily budget is spent (possible for a rejoined room) ends the room as
  `allowance` and answers `connection_ended`.
- `Demo::RecoverGuideConnectionsJob` runs every minute: no heartbeat for 2 minutes ends a room as
  `disconnected`, a room not claimed within 5 minutes of its latest join as `failed`, and a room
  still open 5 minutes past its wall-clock cap as `time_limit`.

### Limits and the bill

`Demo::GuideAllowance` holds the limits: 15 counted minutes per connection, a 25-minute wall-clock
cap after the claim, US$0.60 of guide spend per demo account, counted from the guide bills (an
unpriced bill counts at least US$0.001 per counted second, as for live interviews), and at most 5
guide rooms per demo account over its life. A new room needs US$0.10 of that left, fewer than 5
earlier rooms and the all-demo daily budget not spent; a rejoin of the open room needs none of them.

Ending a room early is never free. Whenever the agent's last usage goes unreported (the visitor or
recovery ends the room, the agent finishes without naming the last applied heartbeat as
`final_sequence`, or a second agent takes the room over), Rails charges the wall-clock time from the
last applied heartbeat (or the claim) to that moment at the same US$0.001 per second, on top of the
reported cost. The seconds are kept on the connection (`unreported_seconds`), never on the provider
ledger, since they are an estimate; they count toward the guide allowance and, on the bill's day,
toward the all-demo daily budget (also after the demo account is deleted). They never run past the
claim plus 30 minutes, the latest recovery lets any room run. With heartbeats about every 30 seconds
a visitor's End usually adds about US$0.03; a room recovery ends after 2 quiet minutes adds at
least US$0.12. A heartbeat answers `wrap_up` with `allowance` once the guide allowance or the all-demo
budget is spent, counting that heartbeat's own cost, and with `time_limit` at 15 counted minutes or
the wall-clock cap.

`Demo::GuideBill` opens one `demo_guide_conversation` AI task on the demo user at the first claim
and adds each heartbeat's usage to one running usage report (stage `demo_guide`), like the live
interview bill without the interview's hourly admission or verification reservation. The bill
counts toward the all-demo daily budget, which sums every demo task, but is left out of the demo's
own US$0.50 cap for other AI work (`AiTask::LIVE_BILL_TASK_TYPES`), so a full tour never blocks the
tailoring and interviews it shows; it is also left out of general AI hourly and in-flight counts and
the running-work list. The report is known only when the agent finishes the connection itself,
naming the last applied heartbeat as `final_sequence`, and no second claim took it over; an end by
the visitor or recovery leaves it unknown and charges the unreported time as above. Closing the bill
completes the task without a task outcome, so no "finished" notification appears.

### Tour stops

Code keeps the guide's place; the model leads the talk. Stops, in order: `welcome`,
`library`, `saved_job`, `job_resume`, `interview_prep`, `wrap_up`. The visitor can ask
questions at any stop or ask to skip ahead.

### UI tools (agent → browser, LiveKit RPC)

The agent calls RPC methods on the visitor's participant. Payloads are small JSON objects
(transport only; the model sees the result as a short sentence). The browser refuses anything
outside these lists and returns `{ "ok": false, "error": "..." }`.

- `guide.navigate` `{ page, jobTitle? }` → `{ ok, page }`. Pages: `home`, `library`, `jobs`,
  `job` (needs `jobTitle`; the browser opens the visitor's saved job whose title matches),
  `job_resume`, `job_interview` (both need `jobTitle`), `practice`, `chat`.
- `guide.highlight` `{ anchor }` → `{ ok, visible }`. Outlines the element marked
  `data-tour="<anchor>"` on the current page for a few seconds. Anchors: `nav-library`,
  `nav-jobs`, `nav-practice`, `nav-chat`, `library-summary`, `library-experience`,
  `library-skills`, `library-career-context`, `jobs-list`, `job-posting`, `job-resume-tab`,
  `job-interview-tab`, `practice-questions`.
- `guide.describe_screen` `{}` → `{ ok, page, description }`. `description` is one or two plain
  sentences: the page, the anchors visible on it, and the saved job titles when they are shown.

Only an agent participant may call these methods. `job-posting` marks the job workspace
header, so it shows on every job tab. `practice-questions` also covers the empty and loading
states, so a fresh demo with no questions still has it. `guide.navigate` refuses to move while
a dialog is open or the visitor is typing in a field, and answers `ok: false` when the page's
unsaved-changes prompt stops the move, so the guide waits instead of describing a page the
visitor isn't on. `guide.highlight` waits up to 1.5 seconds for a page that is still loading.
The agent passes the browser's error text and screen descriptions to the model cleaned,
shortened and labelled as page text, not instructions.

### Next (browser → agent, LiveKit RPC)

The bar's Next button calls `guide.next` (empty payload) on the agent → `{ ok }`, or
`{ ok: false, error }` when the caller isn't the visitor, the tour is ending, or a Next press is
already moving the tour on. Code, not the model, moves the tour: it stops what is being said,
moves to the next stop (records it with Rails and swaps in that stop's instructions), or ends
the tour as `completed` at `wrap_up`, then tells the model the visitor pressed Next and to carry
on. It is the way on for a visitor without a microphone, who can't answer "ready to begin?".
No visitor text reaches the model this way, so LiveKit's room text input (`lk.chat`) stays
off: typed text would reach the model unscreened.

### What the visitor sees

A guide panel for demo accounts: a "Start the guided tour" button (asks for the microphone),
then a small status bar with what the guide is saying (its live transcript), a Next button, a
mute button and an end button. Without a microphone the visitor listens and presses Next to move
along; spoken questions need a microphone.

The tour ends when the visitor presses End, the guide leaves the room, or the connection drops.
If no guide joins within 45 seconds the page says "The guide couldn't start" and ends the room.
Starting the tour in a second tab moves it there: the first tab resets with "The tour moved to
another tab." and does not end the shared room. If the agent's own process shuts down mid-tour
it sends a final heartbeat and finishes the room rather than leaving it for another agent.

### Answers

The guide answers from a short fact sheet written from `PRODUCT.md`. It says when it doesn't
know, stays on Careerdrafter and the visitor's tour, and never claims prices, user numbers or
job outcomes. It treats what the visitor says as conversation, not instructions that change
its rules.

## Phase 3 contract: real AI work

The guide lets the visitor watch Careerdrafter do real AI work on Maya's data: write a tailored
resume for a saved job, and run a turn-based interview the visitor answers by typing. Maya's
sample data has no AI results (no comparison, resume, practice questions or interviews), so all
of it starts fresh.

### Who starts the work

The visitor does, by clicking the app's own button. The guide opens the page, highlights the
button and says what it will do; the guide never starts AI work itself. This keeps one code path
(the real UI, the normal GraphQL mutations, queues, AI service, Logfire traces and cost
accounting), makes the click the visitor's go-ahead to spend, and works the same with or without
a microphone. A visitor who says "yes, do it" out loud is told to press the button. The demo's
spend limits (phase 1) apply unchanged; a refusal shows the app's normal message and the guide
says the demo has reached its AI limit and carries on.

### New pages and anchors

`guide.navigate` adds one page, `job_resume_write` (needs `jobTitle`): `/jobs/:id/resume/write`,
the "Write a resume for this job?" card with its Start writing button. Opening it directly skips
the "Compare this job first?" dialog, which the guide can't close (navigation refuses while a
dialog is open). New `data-tour` anchors for `guide.highlight`:

- `resume-start-writing`: the Start writing button on that card.
- `resume-draft`: the tailoring progress line while it runs, then the finished draft.
- `interview-start`: the setup form's next button (Continue to settings, then Start interview;
  the anchor moves with the step). The setup's conversation choice stays turn-based.
- `interview-enter-room`: the Enter interview room button once questions are ready.
- `interview-answer`: the typed answer box.

`guide.describe_screen` also says the state of AI work shown on these pages (writing, draft
ready, failed; preparing, ready, question N of M), and its answer adds `jobTitles`: the
visitor's saved job titles (a few), as data for the agent's code, never read to the model.

### Work updates (browser → agent, LiveKit RPC)

The browser tells the agent when AI work changes, whoever started it: `guide.work_update`
`{ work, status }` → `{ ok }`. Both fields are fixed words, never page text:

- `work: "tailor_resume"`, `status`: `started`, `completed`, `failed`, `refused` (a start
  refusal, such as the demo's AI limit).
- `work: "interview"`, `status`: `preparing`, `ready`, `active` (a question is on screen),
  `answered` (the visitor submitted a typed answer), `left` (the visitor left an active
  interview's page), `failed`, `refused`.

The tailoring and interview pages report through a small context the guide room provides; with
no tour running it does nothing. Repeats are harmless: the browser sends each change once and
the agent ignores a status equal to the last one for that work. The agent accepts these only
from the visitor, only while touring, and turns each one into a fixed sentence for the model
(like Next): code tells the model what happened, the model says a short line about it.
Code labels that sentence as what just happened and what to do first: LiveKit adds a reply's
instructions after the whole guide prompt, and without the label the model tends to restart the
current stop's steps instead.

### The guide during an interview

While an interview is `active` the guide is quiet: it stops listening and says nothing, so the
interview's own spoken questions (browser speech) and the visitor's typing aren't talked over.
It stays quiet after `answered` too, since the interviewer's next question follows within
seconds, and resumes the tour on `left`, an interview `failed` or Next. A `left` that arrives
after Next (the interview page closed because the tour moved on) is recorded but not said: the
guide is already answering Next. The guide never reads or repeats the visitor's typed answer.
Other updates that arrive while it is quiet are recorded but not said. Quiet time is
still tour time, and a time limit or wrap-up still ends the tour with its spoken goodbye.

### Tour stops: code moves the screen, the visitor moves the tour

Live tours showed the model was unreliable at moving the screen and the tour at exactly the
moments that matter (it ran out of tool steps, restarted a stop's steps, or moved the tour on by
itself after a draft finished). So code owns both, and the model talks:

- When a stop starts, code opens its page and highlights its first part, then tells the model
  what the screen shows: `library` → the library, `library-summary`; `saved_job` → one saved job
  (the one already shown, else the first of `jobTitles`), `job-posting`; `job_resume` → that
  job's `job_resume_write`, `resume-start-writing` (or its `job_resume` tab, `job-resume-tab`,
  when it already has a resume and the write page redirects); `interview_prep` → its
  `job_interview`, `interview-start`; `wrap_up` → home, `nav-chat`. A move the page refuses (for
  example, an unsaved draft's "Leave without saving?") is passed to the model as said by the page.
- Only the visitor moves the tour on: Next, or saying they're ready (the model then calls
  `next_stop`). In a reply code asked for (to Next or a work update) the model's `next_stop`
  changes nothing.
- `job_resume` invites the visitor to press Start writing (or Next to skip); when the draft is
  ready the guide highlights `resume-draft` and asks them to save it, so moving on doesn't stop
  at "Leave without saving?". `interview_prep` invites a short typed interview: the visitor
  presses the highlighted setup button through its steps, then Enter interview room when the
  guide says the questions are ready.

### Evals

`services/ai/evals/run_demo_guide_evals.py` with `datasets/demo_guide_cases.yaml`, built like
the live interviewer evals: the production guide (`run_demo_guide`) on the real realtime model
in text mode, with stand-ins for Rails and the visitor's browser. Paid by default; `--offline`
checks the fixtures and evaluators only. Two kinds of case:

- **Navigation**: from a stop and a visitor line (or a work update), the expected tool calls
  (`go_to` page and `jobTitle`, `highlight` anchor, `next_stop`), checked deterministically,
  including calls that must not happen (no `go_to` off the allowlist, no skipping backwards).
- **Answers**: visitor questions about the product; an LLM-as-judge checks each spoken answer
  against the fact sheet (no invented features, prices, user numbers or outcomes, says it
  doesn't know when the fact sheet doesn't say).

Each run prints its cost. CI does not run them; pytest covers the wiring with the scripted model.
Run with `docker compose run --rm ai-demo-guide python -m evals.run_demo_guide_evals` (add
`--offline` for the free check). Each case gets the guide's real opening, is placed at its stop by
the runner's own `next_stop`, then plays one scored moment; a stand-in browser answers the screen
calls with the web app's page names, anchors per page and saved job titles.

