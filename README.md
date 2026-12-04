# Asset Management: risk profiling and portfolio recommendation

A customer answers a 15-question suitability questionnaire. The API scores their
risk profile, turns it into a target allocation with one ETF per sleeve, stores
everything in one immutable record, and the results page explains it in plain
words, with live fund figures (or snapshot figures when Yahoo is unavailable).

- **Web:** Next.js 16 (`web/`). The browser only talks to the Next server, which
  holds the API key.
- **API:** FastAPI + Postgres (`api/`). Strict validation, a versioned
  deterministic scorer, an insert-only table.
- **Docs:** [architecture](docs/architecture.md), [scoring v2](docs/scoring_v2.md)
  (v1: [scoring](docs/scoring.md)), [recommendation](docs/recommendation.md),
  and the original [brief](docs/brief.md).

## How to run it

Needs Python 3.12+, [Poetry](https://python-poetry.org), Node 20+, pnpm, and
Postgres 14+.

**1. Database** (once):

```sh
createdb -O asset-management asset-management            # database owned by a role called asset-management
cd api && cp .env.example .env         # set API_KEY, DATABASE_URL, MIGRATIONS_DATABASE_URL
poetry install
poetry run alembic upgrade head        # runs as MIGRATIONS_DATABASE_URL (the owner)
psql -d asset-management -v app_password='…' -f scripts/create_app_role.sql   # as a superuser
```

The last step creates `asset_management_app`, the login the API uses: it can read and
insert, nothing else, and row-level security shows it only the signed-in user's
results. Don't skip it: the API refuses to start as the owner, a superuser or a
`BYPASSRLS` role, because row-level security wouldn't apply to them.

**2. API** (port 8001):

```sh
cd api && poetry run uvicorn main:app --env-file .env --port 8001
```

Optional: add `OPENROUTER_API_KEY` to `api/.env` for the "In plain words" AI
summary on the results page. Without it, that section simply doesn't appear.

**3. Web** (port 3000):

```sh
cd web && cp .env.example .env.local   # API_KEY must match api/.env
pnpm install && pnpm dev
```

Open http://localhost:3000, answer the questionnaire, and you land on your result.

**Health checks** (no key needed; short status codes only, never hosts or errors):

```sh
curl -s localhost:8001/health      # API: 200 ok/degraded, 503 when the database is down
curl -s localhost:3000/api/health  # web: 200 while it serves, plus whether the API answers
```

See [architecture § 7](docs/architecture.md#7-health-checks) for the fields.

Optional rate-limit settings for the web server (in `web/.env.local`; defaults shown):

| Variable | Default | What it limits |
|---|---|---|
| `RATE_LIMIT_SUBMIT_PER_MINUTE` | 10 | Submissions per client per minute |
| `RATE_LIMIT_SUBMIT_PER_DAY` | 50 | Submissions per client per 24 hours |
| `RATE_LIMIT_RESULTS_PER_MINUTE` | 60 | Result pages opened per client per minute |
| `RATE_LIMIT_EVENTS_PER_MINUTE` | 120 | `POST /api/events` per client per minute |
| `TRUST_PROXY` | unset | Set to `1` only behind a reverse proxy that puts the caller's address last in `X-Forwarded-For` (by setting or appending it). Then each IP gets its own allowance. Unset, everyone shares one. |
| `RATE_LIMIT_SHARED_MULTIPLIER` | 10 | When everyone shares one allowance: the per-minute limits are multiplied by this, and there is no daily cap |

Optional: set the same `STATS_TOKEN` (32+ random characters) in `api/.env` and
`web/.env.local` to turn on http://localhost:3000/stats, a page of usage and
failure counts. You type the token once. Without it, `/stats` is a 404.

**Tests:**

```sh
cd api && poetry run pytest            # ~700 tests; database tests skip if Postgres is unreachable
cd web && pnpm test                    # form validation against the shared cases
cd web && pnpm build && pnpm test:e2e  # Playwright; API mocked except the opt-in full-stack test
# E2E_FULL_STACK=1 pnpm test:e2e       # also submit for real (API + database running)
```

## What I cut, why, and what's next

- **AI explains, it never decides.** The profile and portfolio come from tested,
  versioned rules. An AI model (via OpenRouter) only writes the optional "In plain
  words" summary from facts the code already calculated. Every number and fund in
  it is checked against the result before it's shown, and it's stored once so it
  never changes. It doesn't read the free-text notes. Next: use it to flag notes a
  person should look at (for example "I need this money for surgery next year"),
  never to change the score.
- **No accounts.** A result is reachable by anyone who has its link (an
  unguessable id). Answers are not tied to a person. Submitting and opening
  results are rate-limited on the Next server, in memory (one server only; see
  [architecture](docs/architecture.md#9-rate-limits)). Without accounts, a person
  is recognised by their IP address, and only when a reverse proxy we control
  reports it (`TRUST_PROXY=1`). Otherwise everyone shares one, larger,
  per-minute allowance. Next:
  sign-in, results tied to the customer, and limits counted per signed-in user.

  unguessable id). Answers are not tied to a person, and there is no rate
  limiting. Next: sign-in, results tied to the customer, and rate limits on the
  Next route.
- **Stats behind a shared token.** `/stats` counts how far people get and what
  fails, from an insert-only event log that holds codes only, never answers.
  Access is one shared `STATS_TOKEN` for now. Next: an admin role once accounts exist.
- **Fund-list gaps are disclosed, not solved.**
  - There are no currency-hedged funds, so EUR and GBP customers carry US-dollar
    risk. The results page warns about it, prominently for cautious profiles.
  - There's no Sharia-compliant cash or gold fund, so those parts stay as plain
    cash.
  - SPSK is the only sukuk fund, so a Sharia portfolio's whole bond share is in
    one fund.

  Next: add hedged share classes and more Sharia funds to the list, and only
  then change the allocations.
