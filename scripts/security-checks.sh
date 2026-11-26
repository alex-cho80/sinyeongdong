#!/usr/bin/env bash
# RELEASE GATE (`make security`): security regression checks (Task 17A). Run before every release;
# a plain `pytest` SKIPS the repo-wide scans, this script turns a skip into a failure.
# Everything runs in containers under its OWN compose project name, so a running dev stack
# (project "phase1-mvp") is never stopped, reset or reused.
#
#   scripts/security-checks.sh backend    # pytest tests/security (+ whole backend suite) with repo-scan tests enforced
#   scripts/security-checks.sh frontend   # vitest (XSS rendering, sink grep, production CSP) + tsc
#   scripts/security-checks.sh build      # production `next build` + bundle/CSP/source-map/env-sentinel checks,
#                                         # `next start` black-box header checks, e2e-hook positive control
#   scripts/security-checks.sh audit      # pip-audit, npm audit, bandit, ruff (report only; needs network)
#   scripts/security-checks.sh all        # backend + frontend + build (not audit)
#
# Env: SEC_PROJECT (compose project, default t17a) and its own network (APP_SUBNET / FRONTEND_IP /
# FRONTEND_E2E_IP, defaults below differ from the dev stack's). The e2e browser suite is separate:
#   docker compose -p t17a --profile e2e up --build --abort-on-container-exit e2e
set -euo pipefail
cd "$(dirname "$0")/.."
P="${SEC_PROJECT:-t17a}"
export APP_SUBNET="${APP_SUBNET:-10.89.42.0/24}" FRONTEND_IP="${FRONTEND_IP:-10.89.42.10}" \
  FRONTEND_E2E_IP="${FRONTEND_E2E_IP:-10.89.42.11}"
DC=(docker compose -p "$P")
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

backend() {
  git ls-files > "$TMP/tracked.txt"
  # repo mounted read-only so the repo-wide scans (tracked files, compose, .env.example, frontend sources) run;
  # REQUIRE_REPO_SCAN=1 turns "repo not mounted" from a skip into a failure.
  "${DC[@]}" run --rm \
    -v "$PWD:/repo:ro" -v "$TMP/tracked.txt:/tracked.txt:ro" \
    -e REPO_ROOT=/repo -e TRACKED_FILES=/tracked.txt -e REQUIRE_REPO_SCAN=1 \
    backend pytest tests -q -p no:cacheprovider
}

frontend() {
  "${DC[@]}" run --rm --no-deps frontend sh -c "npx vitest run && npx tsc --noEmit"
}

build() {
  local rnd; rnd="$(head -c8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  local S_BACKEND="sentinel-backend-$rnd"
  local S_SECRET="SENTINEL-APP-SECRET-$rnd"
  local S_DB="SENTINEL-DB-PASS-$rnd"
  local SENT="$S_BACKEND,$S_SECRET,$S_DB"
  local ENVS=(-e NODE_ENV=production -e "BACKEND_URL=http://$S_BACKEND.invalid:8999"
              -e "APP_SECRET_KEY=$S_SECRET" -e "CONNECTION_ENC_KEY=$S_SECRET"
              -e "DATABASE_URL=postgresql://u:$S_DB@db/x" -e "POSTGRES_PASSWORD=$S_DB" -e "SENTINELS=$SENT")

  echo "== 1/3 positive control: build WITH NEXT_PUBLIC_E2E=1, the scan must find the e2e hook"
  "${DC[@]}" run --rm --no-deps -e NEXT_PUBLIC_E2E=1 -e NODE_ENV=production frontend sh -c \
    "rm -rf .next/* && npx next build >/dev/null 2>&1 && node scripts/security-scan-build.mjs e2e-control"

  echo "== 2/3 production build (NODE_ENV=production, NEXT_PUBLIC_E2E unset, sentinel server env) + bundle scan"
  # pipefail INSIDE the container shell too: a failing `next build` must fail this stage
  "${DC[@]}" run --rm --no-deps "${ENVS[@]}" frontend sh -c \
    "set -eo pipefail; rm -rf .next/*; echo \"NEXT_PUBLIC_E2E vars set: \$(env | grep -c '^NEXT_PUBLIC_E2E' || true)\"; npx next build 2>&1 | tail -25; node scripts/security-scan-build.mjs prod"

  echo "== 3/3 next start (production server): served headers, pages and assets"
  # root so the script can map the sentinel BACKEND_URL host to a stub backend via /etc/hosts
  "${DC[@]}" run --rm --no-deps --user root "${ENVS[@]}" -e "SENTINEL_BACKEND_HOST=$S_BACKEND.invalid" \
    frontend sh scripts/run-served-check.sh
}

audit() {
  echo "== pip-audit (backend dependencies, resolved inside the backend image)"
  # root only for the throwaway `pip install` of the audit tools (the image runs as uid 10001)
  "${DC[@]}" run --rm --no-deps --user root -v "$PWD:/repo:ro" backend sh -c \
    "pip install -q pip-audit bandit ruff >/dev/null 2>&1 && pip-audit --progress-spinner off; echo '== bandit'; bandit -q -r app -ll || true; echo '== ruff'; ruff check app || true" || true
  echo "== npm audit (frontend, production dependencies)"
  "${DC[@]}" run --rm --no-deps frontend sh -c "npm audit --omit=dev || true; npm audit --omit=dev --json | head -c 4000 || true" || true
}

case "${1:-all}" in
  backend) backend ;;
  frontend) frontend ;;
  build) build ;;
  audit) audit ;;
  all) backend; frontend; build ;;
  *) echo "usage: $0 {backend|frontend|build|audit|all}"; exit 2 ;;
esac
