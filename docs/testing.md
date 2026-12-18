# Testing and verification

Run commands from the checkout being changed. The commands below use Docker Compose
for local development. In managed cloud, run checks natively using the installed
runtimes and isolated test settings; see [native development setup](native-development.md).
Choose checks for the behavior you touched; documentation-only edits need link and diff
checks, not the full application suite.

## Docker runs out of networks

Every worktree is its own Compose project with its own network. Docker's default pool only
holds a few dozen, so many worktrees can end in `all predefined address pools have been
fully subnetted`. Remove unused networks with `docker network prune -f`. To stop it coming
back, give Docker smaller subnets in `/etc/docker/daemon.json` and restart Docker:

```json
{"default-address-pools":[{"base":"10.200.0.0/16","size":24}]}
```

Pick a base range that does not clash with your VPN or LAN.

## Reusable development accounts

Create the browser QA accounts in the local development database:

```bash
docker compose exec -T api bin/rails db:seed
```

Sign in at [the local app](http://localhost:5173/sign-in):

| Name | Email | Initial password |
| --- | --- | --- |
| QA Primary | `qa.primary@example.test` | `local cedar lantern harbor 2026` |
| QA Secondary | `qa.secondary@example.test` | `local cedar lantern harbor 2026` |

These are public, synthetic fixture credentials for development only. Both accounts
start confirmed with empty career libraries; no verification email or paid AI call
is needed to create them. Use Primary for normal browser checks and Secondary to
check that private data stays within its account. Use separate browser profiles
for simultaneous sessions, since tabs in one profile share the session cookie.
Use synthetic career and job information when adding data.

`db:seed` only creates missing accounts in `RAILS_ENV=development` (with a ten-year trial and the paid
daily cap, so QA never hits the trial end); it does nothing
in test or production. Rerunning it preserves existing passwords, confirmation
state, and saved work. If a password test changes a QA password, restore the initial
password through Account security afterward. If the password is unknown, request
a reset and open [the local email inbox](http://localhost:3000/letter_opener).
Automated specs continue to use isolated FactoryBot users rather than these accounts.

## Focused checks

| Change | Command |
| --- | --- |
| Rails behavior | `docker compose run --rm api bundle exec rspec spec/path/to_spec.rb` |
| AI worker behavior (offline) | `docker compose run --rm ai-worker pytest -m "not db" tests/test_example.py` |
| AI schema dependency direction | `docker compose run --rm ai-worker pytest tests/test_schema_dependencies.py` |
| AI lint | `docker compose run --rm ai-worker ruff check .` |
| Frontend behavior | `docker compose run --rm --no-deps web npm test -- src/path/Thing.test.tsx` |
| Frontend types | `docker compose run --rm --no-deps web npm run typecheck` |
| Frontend lint | `docker compose run --rm --no-deps web npm run lint` |

Replace example test paths with the relevant files. Omit the test path to run the full
suite. AI tests disable real model requests and remote tracing, and run with CI's
environment: `tests/conftest.py` drops the dev container's `.env` settings (model overrides,
timeouts, provider keys) before anything loads, so a local run matches CI (about four and a half
minutes for the whole suite). Only `db`-marked tests use Postgres and roll back their writes. Run the full AI suite without the marker filter
to include those tests; database tests may skip if Postgres is unavailable. API specs
need the Compose database. See each service's `AGENTS.md` for fixtures and local rules.

## Pull request checks

`.github/workflows/ci.yml` runs on every pull request into `develop` or `master`. For each
of `services/api`, `services/ai` and `apps/web` the PR changes, it runs that service's full
suite and lint: `rspec`; `ruff check` and `pytest -m "not db"`; and the web lint, typecheck
and tests. Untouched services report skipped. CI never calls paid models or runs evals, and
it does not run `db`-marked AI tests.

## Billing in Stripe test mode

Specs use an in-memory fake and never call Stripe. To try Upgrade end to end locally, use a Stripe
account in test mode:

1. In the Stripe dashboard (test mode) create a recurring monthly price and copy its `price_...` id.
2. In `services/api/.env` set `STRIPE_SECRET_KEY` (`sk_test_...`) and `STRIPE_PRICE_ID`. Turn on Stripe Tax
   (test mode) so automatic tax works.
3. Start the webhook forwarder: `docker compose --profile billing up stripe-cli`. It prints a
   `whsec_...` signing secret.
4. Put that value in `STRIPE_WEBHOOK_SECRET` in `services/api/.env` and recreate the api and jobs
   worker (`docker compose up -d --no-deps --force-recreate api api-jobs-worker`).
5. Sign in, open Account > Plan & billing, click Upgrade, and pay with card `4242 4242 4242 4242`
   (any future expiry, any CVC). The page returns to `/account/billing` and switches to Paid within a few seconds.

Without the keys, Upgrade shows "Billing isn't available right now."

## Resume PDF layout checks

The export tests decode actual PDFs with PDF.js. Run the content and geometry checks together:

```bash
docker compose run --rm --no-deps web npm test -- src/features/resume-tailoring/ResumePdfDocument.test.tsx src/features/resume-tailoring/pdfLayoutTestSupport.test.ts
```

`pdfLayoutTestSupport.ts` groups text runs into lines in top-left page coordinates.
Fixture-provided section and entry labels detect headings left at a page end;
large internal gaps and early page endings are review findings. A thin last page
is also a review finding, only for multipage exports, so a short one-page resume
is valid. Extraction failures fail the check rather than masquerading as clean output.
Boundary fixtures cover wrapped entry titles, Unicode and links; the renderer keeps
section titles and entry headers together while entry details remain breakable.
Thresholds follow the current Letter renderer's 40-point vertical margins and need
recalibration if its layout changes. These checks do not predict ATS acceptance.
The approach was informed by [ai-job-search's layout verifier](https://github.com/ai-job-search-dev/ai-job-search/blob/83c788d779b74522bb346145ef675b984bf2d3f7/tools/verify_layout.py);
the implementation uses our existing PDF.js runtime rather than its LaTeX/Poppler geometry.

## GraphQL contracts

After Rails GraphQL changes, export the schema before generating frontend types:

```bash
docker compose run --rm api bin/rails graphql:schema:dump
docker compose run --rm --no-deps web npm run codegen
```

Commit the schema and generated types together. The API schema-dump spec checks that
its SDL matches the implementation. Never edit generated files by hand.

## AI quality evaluations

Run the relevant `services/ai/evals/run_*_evals.py` runner after prompt, model, retrieval,
or agent behavior changes, for example:

```bash
docker compose run --rm ai-worker python -m evals.run_library_retrieval_evals
docker compose run --rm ai-worker python -m evals.run_interview_questions_evals
docker compose run --rm ai-demo-guide python -m evals.run_demo_guide_evals   # voice demo guide
```

The live interviewer and demo guide runners also take `--offline`, which checks their fixtures and
evaluators with no provider calls.

These evaluations call external providers and incur charges. Configure credentials in
ignored environment files first; generative evals also need TypeSafe screening credentials.
Use synthetic or anonymized cases. Pytest tests correctness with fakes; evaluations measure
model quality. See `services/ai/evals/AGENTS.md` for runners and reporting options.

## Isolated worktrees

Use `run` from the worktree instead of `exec`, which may target a container mounted from a
different checkout. Give a separate stack a unique project name (`docker compose -p <name>`).
A new project also has separate dependency/database volumes and may need setup or an image
build. Do not copy production secrets or reset the main stack's volumes to make tests pass.

Every separate stack must use its own host ports, for every service it publishes. The main
checkout owns the defaults (5432, 9324, 9090, 3000, 5173, 5174 and LiveKit's 7880, 7881 and
7882/udp). Two stacks on the same port fail with `port is already allocated`, and whichever started
second breaks. Moving only the ports you plan to open in a browser is not enough: LiveKit, S3 and
the rest publish ports too. This includes `docker compose run`: the container it runs publishes
nothing, but it starts the service's dependencies (db, sqs, s3), and those publish their ports.
Only `run --no-deps` needs no overrides.

Put the overrides in the worktree's root `.env` (ignored by git), which Compose reads on its own.
Pick a block no other stack uses; `docker ps --format '{{.Names}} {{.Ports}}'` shows what is taken.
For example, the block starting at 20000:

```bash
DB_HOST_PORT=20432
SQS_HOST_PORT=20324
S3_HOST_PORT=20090
API_HOST_PORT=20000
WEB_HOST_PORT=20173
LANDING_HOST_PORT=20174
LIVEKIT_HOST_PORT=20880
LIVEKIT_TCP_PORT=20881
LIVEKIT_UDP_PORT=20882
```

The browser-facing settings follow these ports (the web app's API address, Rails CORS and email
links, the AI service's allowed origins, the storage origin and the LiveKit URL), so the stack works
at `http://localhost:$WEB_HOST_PORT` without editing service `.env` files. Do not hand-write a
Compose override that remaps only some ports. Stop the stack with `docker compose -p <name> down`
when you finish so its ports are free again.

For an offline AI check with an existing compatible development image, mount the worktree
explicitly; no database, queue, or environment file is needed:

```bash
docker run --rm --network none -v "$PWD/services/ai:/app" -w /app \
  resume_project-ai-worker:latest pytest -m "not db" tests/test_schema_dependencies.py
```

Rebuild the image if its dependencies differ from the checkout's lockfile.

Some tests override model execution but still construct an OpenAI provider client.
Those tests need a nonempty API key during initialization even though they make no
provider requests. For example, the scraped-job sorting test needs this setup.
Use a dummy value with networking disabled rather than supplying a real credential:

```bash
docker run --rm --network none -e OPENAI_API_KEY=offline-test-placeholder \
  -v "$PWD/services/ai:/app" -w /app resume_project-ai-worker:latest \
  pytest -m "not db" tests/test_scrape_job_handler.py
```

The placeholder only satisfies client initialization. Keep model overrides and
offline test fakes in place; it cannot authenticate a real provider request.

## Offline spoken interview recovery

See [the isolated recovery guide](interview-recovery.md) for deterministic process recovery
without paid providers. [Real browser QA](interview-real-qa.md) uses the original paid
ledger and `127.0.0.2`, keeping cookies separate from a main stack on `localhost`.

For a bounded, no-network timing probe of spoken turn completion → dependent
speech claim, see [interview latency measurements](interview-latency.md). It uses
the actual shared execution runner with synthetic work, not real providers or browser QA.
