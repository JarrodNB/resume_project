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
3. **Real AI work and limits** ([phase 3 contract](#phase-3-contract-real-ai-work)). Code
   leads each stop and presses the app's own buttons, so the work (tailoring and saving a
   resume, a turn-based practice interview) runs as the demo user through the normal queues,
   AI service, Logfire traces and cost accounting while the visitor only watches. The guide
   answers the interview's first questions as Maya through its typed text box, so it keeps the
   only microphone. The spend caps exist from phase 1 and the guide's time and spend limits
   from phase 2. Evals check navigation and that answers match the fact sheet.
4. **Polish** ([phase 4 contract](#phase-4-contract-polish)). Captions that keep the guide's
   newest words in view, pause and take-over (the visitor clicks around on their own and the
   guide waits), and a visit list per link.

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
bin/rails "demo:list_visits[acme-2026-k7f3x2]"                        # one line per demo the link started (phase 4, "Visits")
bin/rails "demo:deactivate_invite[acme-2026-k7f3x2]"
```

`visits_count` and `last_visited_at` count demo accounts the link started. Each of those demos also gets a
visit record of how it went (see [Visits](#visits)).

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

Code leads the tour; the model talks. Stops, in order: `welcome`, `library`, `saved_job`,
`job_resume`, `interview_prep`, `wrap_up`. The visitor only has to watch: code walks through
each stop and moves on by itself (see "Code leads the tour" under phase 3). They can still ask
questions at any stop, ask to move on or skip ahead, or press Next. `next_stop`'s `skip_to` lists only stop names, so
the model can't send a page name such as `job_interview` (it once did, and the skip failed). A
request for a practice or voice interview is a skip to `interview_prep`; the demo's practice
interview is typed, since the tour already uses the visitor's microphone. The welcome greeting
leaves out Maya and the made-up data; the guide brings them up only when asked or when it matters.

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
- `guide.press` `{ anchor }` → `{ ok, pressed }` (phase 3). Outlines one allowlisted button for a
  moment, then clicks it through the app's own code path. See "Code leads the tour".
- `guide.answer` `{ text }` → `{ ok, submitted }` (phase 3). Types the guide's answer as Maya
  into the practice interview's answer box and presses Submit answer.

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
moves to the next stop (records it with Rails and swaps in that stop's instructions) and starts
its walkthrough, or ends the tour as `completed` at `wrap_up`. The tour also moves on by itself,
so Next is only a way to skip ahead. Next while paused also resumes the tour (phase 4).
No visitor text reaches the model this way, so LiveKit's room text input (`lk.chat`) stays
off: typed text would reach the model unscreened.

### What the visitor sees

A guide panel for demo accounts: a "Start the guided tour" button (asks for the microphone),
then a black bar with a blue top rule fixed to the bottom of the screen. The bar has a signal light
for what the guide is doing (blue and pulsing while speaking, yellow while thinking, green while
listening, read from the agent's `lk.agent.state` attribute), what the guide is saying (its live
transcript, two lines that keep the newest words in view), a Pause/Resume button (phase 4), a solid
white Next button, a mute button and an end button. Without a microphone the visitor listens and
presses Next to move along; spoken questions need a microphone.

Opening a demo link starts the tour on its own: the start page leaves a one-time request in
sessionStorage (`guideAutoStart.ts`) and the panel connects as soon as it appears, so the guide is
ready by the time the visitor looks. Browsers play sound only after the visitor has clicked, tapped
or typed on the page, and following a link or typing it in doesn't count. When the browser says
sound is blocked (`navigator.getAutoplayPolicy`, else `navigator.userActivation`), a dialog says
"Your voice guide is ready" with "Start the tour" and "Explore on my own" (which ends the tour
without waking the guide). The first click or key press anywhere starts the audio and
calls the agent's `guide.sound_on` RPC method (no payload; only the visitor may call it, and the
browser retries it a few times in case the guide isn't listening yet). The agent's opening waits
for that call, or for a Next press, which is a click too. With no click within two minutes the
tour ends as `visitor_left` without a word. Code opens the home page itself and the opening is
spoken with no tools: when the model opened the page, it replied again to the tool's result and
greeted the visitor twice. A reload or a later visit doesn't start it again; the
Start button still works.

### Lost replies

OpenAI's realtime API sometimes answers far too late (once, 35 seconds after a skip ahead). LiveKit
then drops the reply, and the guide would sit silent with the tour and screen already moved. The
agent watches every reply (`speech_created`). When one ends with a `RealtimeError`, it waits a
second and asks the model again with `REPLY_LOST` and the current stop. That retry can't move the
tour, the same as a reply code asks for after Next. After three lost replies in a row the tour ends as
`failed`. Nothing is retried while the tour is ending.

The connection to OpenAI can also drop and come back on its own. LiveKit reconnects, but it quietly
ends whatever the guide was saying as if it had finished, so the walkthrough or the wait before moving
on would carry on after a sentence cut in half. The agent counts reconnects (`session_reconnected`),
and a line code asked for that a reconnect cut off is said once more.

A slow upload makes this happen on every turn. The worker streams the visitor's audio to OpenAI as
24 kHz PCM, about 64 KB/s, and OpenAI handles a session's events in order, so on a link that
uploads less than that (a VPN on home Wi-Fi measured about 20 KB/s) every acknowledgement falls
further behind: 6 s, then 21 s, then 31 s. Retries can't catch up. Live interviews stream the same
way. Run the guide where upload is plentiful (the production server); to test it locally, turn
the VPN off.

### Sounds that aren't words

LiveKit's voice detector takes any sound as a visitor turn: a click, a cough, a fan. The realtime
model then answered it anyway, usually with filler such as "Nice!". The visitor's audio is
transcribed by OpenAI only after the turn ends, so before the guide replies, `on_user_turn_completed`
waits up to 2.5 seconds for that turn's transcript (`user_input_transcribed`). A turn with no words
gets no reply, and neither does a turn of only filler words such as "okay", "yeah" or "thank you"
(`FILLER_WORDS` in `demo_guide/agent.py`): that is backchannel, and also what transcription makes of
a cough or a fan. A turn whose transcript doesn't arrive in time is answered anyway, since a real
question must not go unanswered. The logs record each turn's word count; its words are in the Logfire trace with the rest of the
conversation.

### Answers

The guide answers from a short fact sheet written from `PRODUCT.md`. It says when it doesn't
know, stays on Careerdrafter and the visitor's tour, and never claims prices, user numbers or
job outcomes. It treats what the visitor says as conversation, not instructions that change
its rules.

## Phase 3 contract: real AI work

The guide shows the visitor Careerdrafter doing real AI work on Maya's data: it writes and saves
a tailored resume for a saved job, and sets up a short turn-based practice interview whose first
questions it answers as Maya. Maya's
sample data has no AI results (no comparison, resume, practice questions or interviews), so all
of it starts fresh.

### Who starts the work

The guide does, through the app's own buttons (`guide.press`), so the visitor only has to watch.
This keeps one code path (the real UI, the normal GraphQL mutations, queues, AI service, Logfire
traces and cost accounting). An earlier version asked the visitor to press each button; in live
tours that read as homework, so the demo now runs itself. The demo's spend limits (phase 1) apply
unchanged; a refusal shows the app's normal message and the guide says the demo has reached its
AI limit and carries on. The visitor can still click around on their own at any time.

### New pages and anchors

`guide.navigate` adds one page, `job_resume_write` (needs `jobTitle`): `/jobs/:id/resume/write`,
the "Write a resume for this job?" card with its Start writing button. Opening it directly skips
the "Compare this job first?" dialog, which the guide can't close (navigation refuses while a
dialog is open). New `data-tour` anchors for `guide.highlight`:

- `resume-start-writing`: the Start writing button on that card.
- `resume-draft`: the tailoring progress line while it runs, then the finished draft.
- `resume-save`: the draft's Save resume button.
- `interview-setup-conversation`, `interview-setup-type`, `interview-setup-difficulty`,
  `interview-setup-interviewer`, `interview-setup-length`: the setup's rows, top to bottom, so the
  guide starts at the top of the setup instead of scrolling to its last button.
- `interview-length-short`: the Short round choice.
- `interview-start`: the setup form's next button (Continue to settings, then Start interview;
  the anchor moves with the step). The setup's conversation choice stays turn-based.
- `interview-answer-settings`: the answer settings step; `interview-mic-tap`: its Tap microphone
  choice. The guide picks Tap, because by default the microphone opens after each question and
  would record the guide's voice and block Submit answer.
- `interview-enter-room`: the Enter interview room button once questions are ready.
- `interview-answer`: the typed answer box; `interview-submit` marks Submit answer for
  `guide.answer` only (not highlightable or pressable).

`guide.press` accepts only `resume-start-writing`, `resume-save`, `interview-length-short`,
`interview-mic-tap`, `interview-start` and `interview-enter-room`. It refuses while a dialog is
open and waits briefly for a disabled button to become enabled. `guide.answer` refuses an empty
answer, one over 1,500 characters, or a box that already holds the visitor's own text.

Highlighting scrolls only when the part isn't fully on screen: a short part to the middle, a tall
one to its top.

`guide.describe_screen` also says the state of AI work shown on these pages (writing, draft
ready, failed; preparing, ready, question N of M with the interviewer's question, which is
Careerdrafter's own generated text), and its answer adds `jobTitles`: the
visitor's saved job titles (a few), as data for the agent's code, never read to the model.

### Work updates (browser → agent, LiveKit RPC)

The browser tells the agent when AI work changes, whoever started it: `guide.work_update`
`{ work, status }` → `{ ok }`. Both fields are fixed words, never page text:

- `work: "tailor_resume"`, `status`: `started`, `completed`, `failed`, `refused` (a start
  refusal, such as the demo's AI limit).
- `work: "interview"`, `status`: `preparing`, `ready`, `active` (a question is on screen and the
  interviewer has finished reading it out), `answered` (an answer was submitted), `left` (the visitor left an active
  interview's page), `failed`, `refused`.

The tailoring and interview pages report through a small context the guide room provides; with
no tour running it does nothing. Repeats are harmless: the browser sends each change once and
the agent ignores a status equal to the last one for that work. The agent accepts these only
from the visitor, only while touring. Finished work gets its own walkthrough (`completed`
resume: highlight the draft, then press Save resume; interview `ready`: press Enter interview
room). `failed`, `refused`, `left` and `active` become a fixed sentence for the model. Work that
just started has none, since the press step that started it already said so.
Code labels that sentence as what just happened and what to do first: LiveKit adds a reply's
instructions after the whole guide prompt, and without the label the model tends to restart the
current stop's steps instead.

### The guide during an interview

On each `active` question the model is asked to read it (`describe_screen`) and answer it as Maya
with `answer_as_maya`: first person, three to five sentences, one concrete example. The guide
stops hearing the visitor while the interview is on screen, because their microphone would pick
up the interviewer's voice. After two answers the next question moves the tour on to `wrap_up`
(`INTERVIEW_SHOWN`: the guide says the interview would carry on like this, with feedback at the
end). A `left` after the tour moved on is recorded but not said; a `left` while still in the
interview, or a `failed`, hands the tour back with a line.

### Code leads the tour

Live tours showed the model is unreliable at leading: it fired several highlights in a burst
without talking about them, stopped after the first part of a page, or moved the tour on at the
wrong moment. So code leads and the model talks, as the live interviewer does:

- When a stop starts, code opens its page and highlights its first part (`_show_stop`):
  `library` → the library, `library-summary`; `saved_job` → one saved job (the one already shown,
  else the first of `jobTitles`), `job-posting`; `job_resume` → that job's `job_resume_write`,
  `resume-start-writing` (or its `job_resume` tab when it already has a resume, which then gets a
  walkthrough of the existing draft instead); `interview_prep` → its `job_interview`, the top of
  the setup; `wrap_up` → home, `nav-chat`.
- Then code walks through the stop (`STOP_WALKTHROUGHS` in
  `services/ai/prompts/demo_guide_instructions.py`): for each step it highlights or presses one
  part, then has the model say a line about it with tools off, so what is shown and what is said
  match and nothing is skipped. Lines are one or two short sentences and stay high level; a press
  that only moves the setup along (the interview's length and microphone settings, saving the
  resume) has no line and says nothing. Each step waits for a quiet moment (nothing being said, the
  visitor not talking and not just finished), so a question in between is answered first. A
  press that fails ends the walkthrough with a short line.
- Once a stop's walkthrough is done, no AI work is running and nobody has talked for five seconds,
  code moves the tour on; at `wrap_up` that ends the tour with the goodbye. The visitor can also
  say they're ready, ask to skip ahead (the model calls `next_stop`) or press Next. In a reply code
  asked for, the model's `next_stop` changes nothing.

### Evals

`services/ai/evals/run_demo_guide_evals.py` with `datasets/demo_guide_cases.yaml`, built like
the live interviewer evals: the production guide (`run_demo_guide`) on the real realtime model
in text mode, with stand-ins for Rails and the visitor's browser. Paid by default; `--offline`
checks the fixtures and evaluators only. Two kinds of case:

- **Navigation**: from a stop and a visitor line (or a Next press or work update), the expected
  calls (`go_to` page and `jobTitle`, `highlight` anchor, `next_stop`, `answer_as_maya`, and the
  moves and presses code makes in a walkthrough), checked deterministically,
  including calls that must not happen (no `go_to` off the allowlist, no skipping backwards).
- **Answers**: visitor questions about the product; an LLM-as-judge checks each spoken answer
  against the fact sheet (no invented features, prices, user numbers or outcomes, says it
  doesn't know when the fact sheet doesn't say).

Each run prints its cost. CI does not run them; pytest covers the wiring with the scripted model.
Run with `docker compose run --rm ai-demo-guide python -m evals.run_demo_guide_evals` (add
`--offline` for the free check). Each case gets the guide's real opening, is placed at its stop by
the runner's own `next_stop`, then plays one scored moment; a stand-in browser answers the screen
calls with the web app's page names, anchors per page and saved job titles.

## Phase 4 contract: polish

### Captions

The bar shows what the guide is saying as it says it (`lk.transcription`). The caption is two
lines tall; a longer line scrolls up as it grows so the newest words stay in view, with the older
ones fading out at the top. While the tour is paused the bar shows the paused status instead.

### Pause and take-over (browser → agent, LiveKit RPC)

The visitor can stop the guide and look around on their own, then hand the tour back.

| Method | Payload | Sent when |
| --- | --- | --- |
| `guide.pause` | `{ reason: "button" \| "took_over" }` (empty means `button`) | The bar's Pause button, or a click of the visitor's own on the app while the tour runs (take-over) |
| `guide.resume` | `{ wandered: boolean }` (empty means `false`) | The bar's Resume button; `wandered` is whether the visitor left the page the tour paused on |

Both answer `{ ok }`, or `{ ok: false, error }` when the caller isn't the visitor, the tour is
ending or the payload isn't one of these (demo_guide/visitor_controls.py). A repeat is accepted and
changes nothing. When the guide refuses or doesn't answer, the bar goes back to how it was. Pause
and Resume are off while the connection is coming back.

A take-over is a click the browser marks as trusted (`event.isTrusted`) on something the visitor
can use (a link, button, form field, label, tab, menu item, option or editable text), outside the
guide's bar (`data-demo-guide-controls`) and outside dialogs (`guideTakeOver.ts`). The guide's own
presses are programmatic, so they never count; neither does a click on empty space or plain text,
the end of a drag that selected text, scrolling, moving focus with the keyboard, the click that
turned the sound on, any click before the sound is on, or a click while a Next press is waiting
for the guide (Next resumes the tour anyway).

`guide.press` and `guide.answer` check the browser's own paused state before acting, again after
each wait and right before the click; a paused tour gets `{ ok: false, error, paused: true }`
(and an answer already typed is taken back out), and the agent does that step again once the
visitor resumes instead of counting it as failed.

While paused, the agent:

- interrupts what is being said, stops hearing the visitor and doesn't move the tour on by itself;
- leaves the screen alone: `guide.navigate`, `guide.highlight`, `guide.press` and `guide.answer`
  are not sent, and a model tool asking for one is told the visitor paused the tour. A page or
  highlight code owed in that time (a pause during a move to the next stop) is shown on resume;
- holds the stop's walkthrough. Once resumed, the step the pause cut off is done again (its
  highlight and its line), but a press that went through is never pressed twice;
- records work updates as usual but holds their reply, and holds the line code would say after
  moving the tour on. Once resumed, the latest held reply is said after the resume line (moving
  on after the guide's interview answers wins over a reply);
- still counts the time toward the 15-minute cap. A pause longer than 5 minutes
  (`PAUSE_LIMIT_SECONDS`) ends the tour as `idle`, with no goodbye over the visitor's exploring;
  the bar then says the tour ended after a long pause.

On `guide.resume` the agent hears the visitor again and has the model say one short line
(`RESUMED`, tools off) about picking up where it left off. When the visitor wandered off (or a
screen move is owed), and it isn't a practice interview:

- if this stop's walkthrough hasn't pressed anything yet, code reopens the stop's page and walks
  it again from its first step (a walkthrough that had already finished isn't walked again);
- once it has pressed a button (Start writing, the interview setup's buttons), the screen has moved
  on from the stop's first page to somewhere only that press reaches, such as the interview room,
  so code doesn't go back: it carries on where it was, and a step that no longer fits ends the
  walkthrough with a short line like any failed step.

Without wandering, the held walkthrough carries on, redoing the step the pause cut off. A pause
that lands again while the page is being put back keeps the held reply for the next resume. Next
while paused resumes and moves on to the next stop, with no resume line. A pause before or during
the opening holds it, and it is said (again) once the visitor resumes. A visitor turn the guide was
still checking for words when the pause came gets no reply.

### Visits

Each demo a link starts gets a `DemoVisit` row (`Demo::VisitLog`), so an operator can see how each
visit went, not just how many there were. It holds the link, the demo account (cleared when cleanup
deletes the account, so the visit outlives it), `started_at`, `guide_started_at` (when the guide
agent first claimed a room, so a room the guide never joined doesn't count as the visitor getting
the guide), `guide_rooms_count` (rooms the visitor opened; a rejoin of the open room isn't one), `last_stop` and
`furthest_stop` (by tour order), `guide_end_reason` (the latest room's) and `guide_seconds` (each
room's counted plus unreported seconds, added once when the room ends, whoever ends it; a claim
refused because the allowance is spent ends the room with nothing to add). No IP
address, browser or other personal data. Deleting a link deletes its visits. Demo accounts made
before visits were recorded have none, and nothing is recorded for them.

```bash
bin/rails "demo:list_visits[acme-2026-k7f3x2]"   # newest 500 first: started, guide yes/no, rooms, last and furthest stop, end reason, guide minutes
```

