# Convenience targets. Every target runs in containers under its own compose project.
.PHONY: security security-backend security-frontend security-build audit recalc

## RELEASE GATE: backend suite with repo-wide scans enforced + frontend tests/tsc + production build checks
security:
	scripts/security-checks.sh all

security-backend:
	scripts/security-checks.sh backend

security-frontend:
	scripts/security-checks.sh frontend

security-build:
	scripts/security-checks.sh build

## dependency audit / static analysis (report only, needs network)
audit:
	scripts/security-checks.sh audit

## one-off after deploying an engine change: rebuild voter units + recalculate (audited)
recalc:
	docker compose exec backend python -m app.cli recalc
