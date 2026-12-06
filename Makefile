# Shortcuts for the commands in README.md and docs/operations.md. CI runs these
# same targets, so they stay in step with it. Run `make` to list them.

PNPM ?= pnpm
PYTEST_ARGS ?=

.DEFAULT_GOAL := help
.PHONY: help up down test test-api test-web check e2e admin

help: ## List the targets
	@grep -E '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

up: ## Start the whole app in Docker (needs .env; see README)
	docker compose up --build

down: ## Stop the app (your data stays; add -v by hand to delete it)
	docker compose down

test: test-api test-web ## All unit tests: API and web

test-api: ## API tests (database tests skip if Postgres is unreachable)
	cd api && poetry run pytest $(PYTEST_ARGS)

test-web: ## Web unit tests
	cd web && $(PNPM) test

check: ## Lint and type checks, as CI
	cd web && $(PNPM) lint && $(PNPM) typecheck

e2e: ## Browser tests against the running Docker app, as CI
	cd web && E2E_FULL_STACK=1 E2E_BASE_URL=http://localhost:3000 \
		E2E_ADMIN_COMMAND="docker compose exec -T web node scripts/admin.mts" \
		$(PNPM) test:e2e

admin: ## Make an account admin in Docker: make admin EMAIL=you@example.com
	@test -n "$(EMAIL)" || { echo "Usage: make admin EMAIL=you@example.com"; exit 2; }
	docker compose run --rm --no-deps web node scripts/admin.mts grant "$(EMAIL)"
