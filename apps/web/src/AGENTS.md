# AGENTS.md — apps/web/src

## Purpose

Source of the web app, organized by feature.

## Contents

- `main.tsx` — entry point (applies the saved color theme before rendering); `App.tsx` —
  AuthProvider > SessionApolloProvider > router
- `appRoutes.tsx` — route table (public auth pages; signed-in pages inside `AppLayout`, grouped
  under Home (`/`), `/jobs`, `/library`, and `/practice`; old paths redirect to their new homes; unknown URLs show a 404 page)
- `index.css` — Tailwind + shadcn theme variables: warm paper and forest ink in light
  mode, deep forest in `.dark`; shared responsive workspace/auth styles and section icon accents
  (`--section-<tone>-accent`). Root `DESIGN.md` records the main app visual system
- `features/auth/` — sign-in/up pages, cookie-session bootstrap/context, route guards
- `features/demo/` — public `/demo/:code` demo links (`DemoStartPage` calls `POST /auth/demo` through
  `AuthProvider.startDemo`, the same session switch as sign-in). It starts on its own at most once per code per
  page load (the guard is module state, because session reloads remount routes); every retry is a click, and a
  signed-in real account must confirm first. Also the demo banner in `AppLayout`, and `DemoAccountGate`, which
  replaces `/account/security` and `/account/billing` with a short note for demo accounts (`user.demoExpiresAt`
  set). `PlanBillingLink` shows demo accounts a plain AI-limit note instead of a billing link, and sign-in says
  "Your demo has ended" when `AuthProvider` sees a demo session end without a sign-out (`demoEnded`).
  See `docs/architecture/demo-guide.md`
- `features/demo-guide/` — the demo voice guide (phase 2): `DemoGuidePanel` in `AppLayout` (demo accounts only; a start strip, then a
  fixed bottom bar with the guide's live line, mute and End), `useDemoGuideRoom` (`joinDemoGuide`/`endDemoGuide` plus the LiveKit room),
  and `guideTools.ts`, the LiveKit RPC methods the guide agent calls (`guide.navigate`, `guide.highlight`, `guide.describe_screen`,
  `guide.press`, `guide.answer`, and `guide.ask_chat`, which sends a fixed sample question for the career chat demo).
  Pages and anchors are allowlisted in `tourTargets.ts`; an anchor is an element marked `data-tour="<anchor>"`, so keep those attributes
  when changing the navigation, library sections, jobs list/board, job header and tabs, the practice questions page (the anchor wraps the empty bank too),
  the resume write card and draft, or the interview setup button, Enter interview room and answer box, the chat's New chat button,
  message box, Send message and newest reply, a saved resume's Download PDF button and the gap analysis's open requirements. Phase 3: `guideWork.ts` (a hub `AppLayout`
  shares through `GuideWorkContext`) and `useGuideWork.ts` let the resume and interview pages report AI work; while a tour runs the room sends
  each change once as `guide.work_update`, otherwise nothing happens
- `features/account/` — data export download and password-confirmed account deletion on `/account/security`, plus `/account-deleted`
- `features/billing/` — `/account/billing` Plan & billing page (plan and dates only); `MutationErrorAlert` (an `ErrorAlert` plus the `PlanBillingLink` when a mutation returns `errorCode: PLAN_ENDED`) is what AI-start screens use; `components/` has no billing knowledge
- `features/legal/` — public `/privacy` and `/terms`; retention numbers in `legalDetails.ts` must match Rails
- `features/chat/` — private saved career-chat workspace, create/list/reopen and paginated accepted history at `/chat/:id?` (`/chat` reopens the most recent chat); generation and streaming use separate execution state; assistant replies render as Markdown (`ChatMarkdown`)
- `features/home/` — Home (`/`): a fixed-size overview that does not grow with the number of jobs: an AI work strip, a stage line
  (job count per stage, each linking to `/jobs?stage=`), and two lanes: "Do next" (at most six jobs whose next
  application step Rails suggests, `jobPipeline`, needs the user, linked to the job tab that handles it) and
  "Practice" (`PracticePanel`: resume an unfinished spoken interview, the written question bank's next step,
  jobs ready for interview practice, review the last interview; read from the existing Practice queries),
  then "Library" (`LibraryHealthPanel`: what the library holds, a grade bar and the next step, from saved section
  reviews; hidden while the library is empty) and "This week" (`WeekPanel`: jobs saved, applications sent,
  interviews practiced and resumes edited in the last seven days, counted from saved dates in `weekActivity.ts`),
  With no saved jobs, or one saved job before a tailored resume is written or the job moves past Not applied, Home shows
  the four starting steps (`FirstRunGuide`: steps tick off as done, step 3 links to the saved job, the current step holds
  the one filled button, the page header has no buttons, and the AI work strip sits above it once a job exists); with
  more jobs, a resume or an application, the dashboard (with jobs but an empty library, a red note points to importing)
- `features/resume-import/` — upload, live parse status, review form, import
- `features/career-library/` — career library page
- `features/job-board/` — shared US listing search with date, resolved city/state, employment, remote arrangement, salary, company, experience, and sorting controls, a collapsible, remembered Filters panel under the keyword box (closed by default, with an active-filter count) holding date, remote, sort, location, experience level and employment type (dropdown multi-selects) and more filters, with results underneath, plus a local hide-saved toggle; results shown as numbered pages of 20 over the loaded roles, plus one unloaded page number while a continuation cursor remains (selecting it or "Next page" at the end fetches one provider batch), title-triggered accessible desktop side/mobile full-screen previews with plain-text details and safe source links, and explicit import into private Jobs; up to five submitted searches (200 provider rows each) retain pages, scroll, save feedback within the Apollo session; larger visits reload after departure (`/jobs/find`, the "Find jobs" tab); Rails owns provider access, caching, and duplicate matching
  - `JobBoardListingRow` — each result shows literal saved-skill mention totals and its top three counts before saving; overflow opens the existing preview with the complete library-order breakdown. `JobBoardPage` reads skills once for all visible rows, with page-level loading/error/retry/empty-library feedback. Counts reuse `features/jobs/skillMentionCounts` and exclude title/company metadata.
- `features/jobs/` — saved jobs: add from a posting link or a pasted ad (live task status) or by hand, a list with a stage filter (`?stage=`) or a drag-and-drop board
  (columns show eight jobs, then "Show more"; list/board choice remembered in localStorage), and the job workspace (`/jobs/:id`: header with stage, edit, and delete, plus Fit, Resume,
  Study, Interview, and Posting tabs)
- `features/study-guides/` — description-only answered study questions on a job's Study tab, five-question generation and append, stable collection pagination, per-batch freshness and live generation status
- `features/gap-analysis/` — compare a job with the career library (the job's Fit tab)
- `features/resumes/` — saved resumes list (`/resumes`) and the editor for resumes whose job was
  deleted (`/resumes/:id`; linked resumes redirect to their job's Resume tab)
- `features/resume-tailoring/` — the job's Resume tab (`/jobs/:id/resume`) and write route
  (`/jobs/:id/resume/write`): generate and review a complete draft, then edit the saved resume,
  with an actual-size PDF preview
- `features/interview-prep/` — written practice at `/practice/questions`: a unified question bank, generation, live status,
  inline question practice, saved answer drafts, feedback/examples, replacement, unsaved navigation warnings, and dismissal of unfinished requests
- `features/interviews/` — real spoken interviews at `/practice/interviews`, two-step setup there (step 1 `InterviewRoleStep`: a practice role, or a non-rejected saved job that continues to that job's Interview tab `/jobs/:id/interview`; step 2 round setup for the practice role; "Practice again" skips to step 2), focus mode while an interview is active (`useFocusMode`), browser recording, owned saved dialogue, direct private uploads, subscription recovery, and saved-audio playback; scripted creation is retired, independent of written practice
- `features/ai-tasks/` — `aiTaskUpdated` subscription and `useAiTaskUpdates`, shared by
  resume import, jobs, gap analysis, resume tailoring, and interview prep
- `components/` — shared app components (layout, section navigation, account menu, section cards, drag-and-drop in
  `components/dnd/`; see `components/AGENTS.md`); `components/ui/` is generated shadcn/ui
- `graphql/` — `createApolloClient.ts` (upload HTTP link + ActionCable link for subscriptions,
  401/explicit CSRF rejection handling), `SessionApolloProvider.tsx` (new client per session), `requestErrorMessage.ts`
  (friendly message for HTTP 429 rate limiting, and "reload the page" when a tab left open across a deploy sends operations the API no longer accepts); `generated/` is
  GraphQL Code Generator output (don't edit)
- `lib/` — `productName.ts` (product name; localStorage keys are derived from it), `textLimits.ts`
  (character caps matching Rails `TextLimits`), `apiConfig.ts` (API URLs), `colorTheme.ts` (light/dark preference in localStorage,
  falling back to the system setting), `openSections.ts` (which page sections are open, also
  in localStorage; missing ids stay collapsed), `formatDateRange.ts`, `utils.ts` (shadcn `cn`)
- `test/` — Vitest setup, `renderPage` helper, synthetic fixtures

## Local Rules

- Auth uses an HttpOnly cookie. Bootstrap retrieves safe user state and a CSRF token;
  HTTP requests send credentials and unsafe requests include the Rails CSRF header.
  WebSockets use the same cookie, without URL credentials. A GraphQL 401 or explicit `invalid_csrf` rejection refreshes local session state
  without replaying writes.
- Signing in or out replaces the Apollo client, so no cached data leaks between users.

- Certifications have a distinct section with name, issuer, issue/expiry dates, credential ID/URL, and description.
- `lib/formatCertificationDates.ts` formats explicit issue and expiry labels.

- Completed interview reviews include explicit on-demand coaching through `CompletedInterviewFeedback` and `useInterviewSessionFeedback`; opening the review/section never starts model work.

- `features/summary-generation/` — reusable explicit generation/review controls, owned task recovery and subscription progress for missing summaries.
