# Production compose

Runs on the single EC2 server created by `../terraform`. Reach the server with
`aws ssm start-session --target <server_instance_id>`; no SSH port is open.

## Deploys

Merging to master (a release PR from `develop`) runs `.github/workflows/deploy.yml`: it builds the four images, pushes them
to ECR tagged with the commit, copies these compose files to the server, restarts the stack
and checks the three public addresses. One image serves `ai-worker`, `ai-http`, `ai-mcp`,
`ai-live` and `ai-demo-guide`, so a change under `services/ai` restarts all five. The restart is
`restart-changed-services.sh`: it runs `docker compose up -d` for every service except the two
LiveKit workers, then handles `ai-live` and `ai-demo-guide` itself, because stopping one waits for
its running rooms. Below, `ai-live` stands for either; `ai-demo-guide` works the same way with a
30-minute drain (`DRAIN_SECONDS` in `services/ai/demo_guide/worker.py`):

- If `ai-live`'s image or config did not change, nothing happens to it.
- If it changed, the new `ai-live` starts next to the old one. Once the new one has registered
  with LiveKit (within 2 minutes, or the deploy fails and the old one keeps serving), the old one
  is renamed `...-ai-live-N-draining-<unix time>` and gets one SIGTERM. It takes no new
  interviews, so LiveKit sends them all to the new worker, and it exits by itself when its
  running interviews end, after 50 minutes at most (the 45-minute wall-clock cap plus a margin,
  `DRAIN_SECONDS` in `services/ai/live_interviews/worker.py`). The deploy does not wait for it,
  and the next deploy removes the exited container.

So a deploy never leaves new live interviews without an interviewer and never cuts off a running
one. While an old `ai-live` is draining, the two workers use more memory than one (it shows in
`docker compose ps` as a second `ai-live`). Do not run a plain `docker compose up -d`, `restart`
or `down` that includes `ai-live` during that time: compose would stop the draining container
again, and a second stop signal makes the worker exit at once. `script/test_restart_changed_services.py`
checks the script against a fake `docker` (`python3 -m unittest discover -s script -p
test_restart_changed_services.py -v` from the repository root); run it and `shellcheck` after
changing the script. AWS access is a role GitHub
assumes for runs on master only (`../terraform/modules/github`), so no AWS keys are stored in
GitHub.

## Before the first release with live interviews

Deploys do not run Terraform. The server stays a t3.small (2 GiB): `ai-live` keeps one warm
interview process (`IDLE_PROCESSES` in `services/ai/live_interviews/worker.py`), and a deploy
briefly runs a second `ai-live` while the old one drains. `ai-demo-guide` keeps no warm process
(`IDLE_PROCESSES = 0` in `services/ai/demo_guide/worker.py`): idle it is one small supervisor
process, and each tour starts a job process on demand (a few seconds before the guide first speaks). Watch memory (`free -m`, `docker stats`)
after the first release and during the first deploy that drains a live interview; if the server
swaps, raise `instance_type` in `../terraform/variables.tf`. One thing must be done by hand before
the release that adds `ai-live` is merged to `master`:

1. **Add the LiveKit secrets.** Put `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` in
   `/opt/app/.env` and in Parameter Store under `/jobapp/prod/` (see [Secrets](#secrets)). A
   container reads `.env` only when it starts: the release's deploy recreates `api` (its image
   changes) and starts `ai-live`, so both pick them up. Added after the release instead, they
   need `api` recreated by hand.

## First-time setup on the server

1. Format and mount the Postgres volume once. Check the device name with `lsblk` first;
   formatting the wrong disk destroys it.

   ```bash
   sudo mkfs.ext4 /dev/nvme1n1
   sudo mkdir -p /srv/postgres
   echo "UUID=$(sudo blkid -s UUID -o value /dev/nvme1n1) /srv/postgres ext4 defaults,nofail 0 2" | sudo tee -a /etc/fstab
   sudo mount -a
   ```

2. Copy this folder to the server (`/opt/app`), then `cp .env.example .env` and fill it in.
   On a rebuilt server, fill in the mail lines (`MAIL_FROM`, `SMTP_*`), then run `bash restore-secrets.sh` to pull every
   secret and setting back from Parameter Store (`/jobapp/prod/*`).
3. Log in to ECR and start the stack:

   ```bash
   aws ecr get-login-password --region us-east-2 | docker login --username AWS --password-stdin "$REGISTRY"
   docker compose --env-file .env --env-file settings.env up -d
   ```

## Secrets

Production secrets are in `/opt/app/.env` on the server, and each one has a copy in Parameter Store
under `/jobapp/prod/` (the server can read it, not write it). The Stripe secrets
(`STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_ID`) need a copy there too when you add
them. When you change a secret, change both. A container reads `.env` only when it starts, so recreate the services that use the
value. Restore tested from the S3 backups on 2026-11-20.

Live interviews need `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET`. Production uses
LiveKit Cloud rather than a LiveKit server of its own: take the project URL (the `wss://...` address
browsers join) and an API key pair from the LiveKit Cloud project's settings. The `api` service
signs room joins with them and `ai-live` and `ai-demo-guide` (the demo accounts' voice guide) connect
with them, so all three read the same values from `.env`. Put each in Parameter Store under
`/jobapp/prod/` too, like the other secrets. The server opens no extra ports for this: both workers
only connect out.

`settings.env` holds the settings that are not secret (registry, buckets, domain, AI models). It is not in git. Its copy is
in Parameter Store under `/jobapp/prod/settings/`, and `bash restore-secrets.sh` writes it, the same way it writes `.env`.
Change one with `aws ssm put-parameter --overwrite --name /jobapp/prod/settings/<NAME> --value <value>`, run the script,
and recreate the services that use it. A deploy never touches either file.

## Alerts

Emails go to the address set in `alert_email` (`../terraform/modules/uptime`):

- `jobapp-site-down`: a Lambda requests the three public addresses every 15 minutes.
- `jobapp-disk-nearly-full`: root disk over 80%, or the server stopped reporting. The server
  reports through `/etc/cron.d/jobapp-disk`, created by hand (it is not in Terraform or this
  folder), so recreate it on a rebuilt server:

  ```bash
  echo '*/15 * * * * root aws cloudwatch put-metric-data --region us-east-2 --namespace jobapp/Server --metric-name RootDiskUsedPercent --unit Percent --value $(df --output=pcent / | tail -1 | tr -dc 0-9) >> /var/log/jobapp-disk.log 2>&1' | sudo tee /etc/cron.d/jobapp-disk
  ```
