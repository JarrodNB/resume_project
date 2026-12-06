#!/usr/bin/env bash
# Exercise real local services with synthetic provider HTTP, never the paid project.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
run_id="$(date -u +%Y%m%d%H%M%S)-$RANDOM"
project="cg-interview-18-synthetic-$run_id"
compose=(docker compose -p "$project" -f "$root/docs/interview-recovery.compose.yml" -f "$root/docs/interview-full-check.compose.yml")
probe="$project-probe"
rails() {
  "${compose[@]}" run --rm --no-deps -e CHECK_RUN_ID="$run_id" -e CHECK_PHASE="$1" -e CHECK_CASE="${case_name:-fault-turn}" -e CHECK_HISTORY_SHA="${history_sha:-}" api bundle exec rails runner script/interview_full_session_check.rb
}
cleanup() { docker rm -f "$probe" >/dev/null 2>&1 || true; "${compose[@]}" stop >/dev/null 2>&1 || true; }
trap cleanup EXIT
"${compose[@]}" up -d db s3
"${compose[@]}" run --rm api bundle exec rails db:prepare
"${compose[@]}" up -d --no-build --wait api api-jobs-worker ai-http
"${compose[@]}" run --rm --no-deps storage-setup
"${compose[@]}" stop ai-http
start_probe() {
  "${compose[@]}" run -d --no-deps --name "$probe" -e CHECK_OPERATION_ID="$operation_id" \
    -e CHECK_PAUSE="$1" ai-http python -m scripts.interview_full_restart_probe >/dev/null
}
wait_barrier() {
  for ((attempt=0; attempt<150; attempt++)); do
    if docker logs "$probe" 2>&1 | rg -q "BARRIER $1"; then return; fi
    sleep 0.2
  done
  docker logs "$probe"
  return 1
}
kill_probe() {
  docker kill --signal KILL "$probe" >/dev/null
  docker rm "$probe" >/dev/null
}
operation_id=$(rails setup | sed -n 's/^OPERATION_ID=//p')
start_probe before_accept
wait_barrier before_accept
kill_probe
"${compose[@]}" up -d --no-build --wait ai-http
rails ready
"${compose[@]}" stop ai-http
rails begin
"${compose[@]}" up -d --no-build --wait ai-http
rails opening
"${compose[@]}" stop ai-http
operation_id=$(rails submit | sed -n 's/^OPERATION_ID=//p')
start_probe lost_receipt
code=$(docker wait "$probe")
docker logs "$probe"
docker rm "$probe" >/dev/null
[[ "$code" == 0 ]]
# The turn committed despite the lost receipt. Continue its saved coaching review,
# then exercise recovery of the independent speech created by that handoff.
history_sha=$(rails retry-prepare | sed -n 's/^HISTORY_SHA=//p')
"${compose[@]}" up -d --no-build --wait ai-http
rails retry-verify
rails recovered
"${compose[@]}" stop ai-http
case_name=after-accept
operation_id=$(rails submit | sed -n 's/^OPERATION_ID=//p')
start_probe after_accept
wait_barrier after_accept
kill_probe
"${compose[@]}" up -d --no-build --wait ai-http
rails full
"${compose[@]}" stop ai-http
rails abandon-setup
"${compose[@]}" up -d --force-recreate --wait s3
"${compose[@]}" run --rm --no-deps storage-setup
rails storage
printf '%s\n' "PASS full-session mocked-provider process check; synthetic volumes retained; PROJECT=$project CHECK_RUN_ID=$run_id"
