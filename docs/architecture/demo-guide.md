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
2. **Voice guide.** A second LiveKit agent (`careerdrafter-demo-guide`) on the existing
   `ai-live` worker and LiveKit Cloud project, using the same realtime model as live
   interviews. Its UI tools reach the browser through LiveKit RPC: go to an allowed page,
   highlight an allowed `data-tour` element, and describe what is on screen as a short
   sentence. Product answers come from a short fact sheet built from `PRODUCT.md`.
   Code keeps the tour's place (library, saved job, tailoring, interview, wrap-up); the
   model leads the talk, like the live interviewer.
3. **Real AI work and limits.** The guide asks the browser to start real actions
   (tailoring, a turn-based interview) as the demo user, so they run through the normal
   queues, AI service, Logfire traces and cost accounting. The interview stop uses a
   turn-based interview answered through its typed text box, so the guide keeps the only
   microphone. The spend caps already exist from phase 1 (see Demo accounts below); phase 3
   adds a 15-minute guide time limit. Evals check navigation and that answers match the fact sheet.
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
