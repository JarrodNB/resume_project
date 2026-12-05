# AGENTS.md — services/api/app/controllers

## Purpose

HTTP entry points. Kept minimal: REST for auth, a single GraphQL endpoint for everything else.

## Contents

- `graphql_controller.rb` — `POST /graphql`; requires a session, puts `current_user` in context
- `auth/sessions_controller.rb` — session bootstrap, `POST /auth/sign_in`, `DELETE /auth/sign_out`
- `auth/registrations_controller.rb` — `POST /auth/sign_up`
- `auth/confirmations_controller.rb` — resend and explicit POST verification; no GET consumes links
- `auth/passwords_controller.rb` — recovery request/reset and signed-in current-password change;
  only password fields, no auto-login or account edit
- `auth/accounts_controller.rb` — `DELETE /auth/account`: password-confirmed permanent deletion
  (`Accounts::DeleteAccountService`), then sign-out. The data export is the `accountExport` GraphQL query
- `auth/demos_controller.rb` — `POST /auth/demo`: starts a demo account from a demo link code
  (`Demo::StartDemoService`), signs out any current account, signs in, and answers like sign-in;
  every unusable link is one 404 `demo_link_unavailable`
- `concerns/browser_session_payload.rb` — the shared session JSON (safe user fields incl. `demoExpiresAt`,
  `csrfToken`, `taskOutcomeCursor`) for bootstrap, sign-in and demo sign-in
- `billing/stripe_webhooks_controller.rb` — public `POST /billing/stripe/webhook`; inherits `ActionController::API`,
  trusts only the Stripe signature on the raw body, and queues `Billing::SyncSubscriptionJob` by subscription id.

## Local Rules

- Browser identity comes from a server-side Rails session with an HttpOnly cookie.
  Bootstrap returns safe user state and a Rails CSRF token. Unsafe requests require
  CSRF; do not introduce bearer-token or query-token alternatives.
- Preserve the shared persisted-session validity check and no-store response headers.
- Don't add REST endpoints for domain data; add GraphQL fields instead.

- `internal/service_callbacks.rb` — shared Bearer-secret check and short DB lock/statement
  timeouts for every `internal/` controller; each names its `service_secret` and busy message.
- `internal/interviews_controller.rb` is the scoped machine-to-machine exception:
  authenticated `/internal/interviews/operations` callbacks use `INTERVIEW_SERVICE_SECRET`
  with the Bearer scheme, never browser identity or a supplied owner ID. It inherits
  `ActionController::API` directly and does not weaken browser session/CSRF rules.
  Persisted operations establish ownership. Business rules stay in `Interviews` services.
- `internal/interview_transcriptions_controller.rb` uses the same service credential for
  bounded pre-answer capture callbacks. Owned capture records establish authority;
  browser capability issuance remains a session-authenticated GraphQL mutation.
- `internal/demo_guide_connections_controller.rb` — the demo voice guide agent's claim, heartbeat,
  tour stop and finish callbacks, with the same service secret as the live interview agent.
  The connection record establishes the demo account; rules stay in the `Demo` guide services.
- `internal/execution_streams_controller.rb` redeems/rechecks observer capabilities only.
  Issuance uses session/CSRF-authenticated GraphQL; attachment never starts execution.

- `internal/chat_controller.rb` resolves persisted ChatOperation owners for bounded machine callbacks authenticated by the generic AI execution secret (interview-secret fallback). Browser chat still uses session/CSRF GraphQL; it cannot invoke private callbacks.
