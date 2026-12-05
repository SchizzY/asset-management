# Asset Management: risk profiling and portfolio recommendation

[![CI](https://github.com/SchizzY/asset-management/actions/workflows/ci.yml/badge.svg)](https://github.com/SchizzY/asset-management/actions/workflows/ci.yml)

A customer answers a 15-question suitability questionnaire. The API scores their
risk profile, turns it into a target allocation with one ETF per sleeve, stores
everything in one immutable record, and the results page explains it in plain
words, with live fund figures (or snapshot figures when Yahoo is unavailable).

- **Web:** Next.js 16 (`web/`). The browser only talks to the Next server, which
  holds the API key.
- **API:** FastAPI + Postgres (`api/`). Strict validation, a versioned
  deterministic scorer, an insert-only table.
- **Accounts:** email + password (Better Auth, in the Next server). Each customer
  sees only their own results, enforced by Postgres row-level security, and can
  delete their account, which makes their answers unreadable for good.
- **Docs:** [architecture](docs/architecture.md), [scoring v2](docs/scoring_v2.md)
  (v1: [scoring](docs/scoring.md)), [recommendation](docs/recommendation.md),
  [accounts design](docs/accounts-design.md), and the original [brief](docs/brief.md).

## How to run it

With [Docker](https://docs.docker.com/get-started/get-docker/) (Compose v2.17 or
later), from the repo root:

```sh
cp .env.example .env      # fill in each value; the file says how to make it
docker compose up --build
```

Open http://localhost:3000 once the log shows `proxy-1` starting. The first start
builds the images and sets up the database, which takes a few minutes (3 to 12 on
a 2-CPU machine, mostly downloads); later starts take seconds. Your results are kept in a Docker
volume between restarts. `docker compose down -v` deletes them. No OpenRouter key
is needed: without one, the results page has no AI summary.

To open it from another computer on your network, set `PUBLIC_URL` in `.env` to
this machine's address, e.g. `PUBLIC_URL=http://192.168.1.20:3000`, then stop the
running stack (Ctrl+C) and start it again with `docker compose up -d`. Sign-in
only works from that exact address.

### Without Docker

Needs Python 3.12+, [Poetry](https://python-poetry.org), Node 22.18+ (it runs
TypeScript scripts directly), pnpm (`corepack enable` installs the pinned
version), and Postgres 14+. Each step starts from the repo root.

**1. Database** (once; `createuser`, `createdb` and `psql` run as a Postgres
superuser, e.g. prefixed with `sudo -u postgres` on Linux):

```sh
createuser --pwprompt asset-management          # the table owner; its password goes in MIGRATIONS_DATABASE_URL
createdb -O asset-management asset-management
cd api && cp .env.example .env         # fill in the values it lists (see the table below)
poetry install
poetry run alembic upgrade head        # runs as MIGRATIONS_DATABASE_URL (the owner)
psql -d asset-management -v app_password='…' -f scripts/create_app_role.sql    # the password in DATABASE_URL
psql -d asset-management -v auth_password='…' -f scripts/create_auth_role.sql  # the password in web's AUTH_DATABASE_URL
```

- `create_app_role.sql` creates `asset_management_app`, the login the API uses: it can read
  and insert (and delete only a customer's data key), and row-level security shows
  it only the signed-in user's results. Don't skip it: the API refuses to start as
  the owner, a superuser or a `BYPASSRLS` role, because row-level security wouldn't
  apply to them.
- `create_auth_role.sql` creates `asset_management_auth` and the `auth` schema it owns, for
  Better Auth's tables (users, sessions, signing keys). The two logins can't read
  each other's tables.

**2. API** (port 8001):

```sh
cd api && poetry run uvicorn main:app --env-file .env --port 8001
```

Optional: add `OPENROUTER_API_KEY` to `api/.env` for the "In plain words" AI
summary on the results page. Without it, that section simply doesn't appear.

**3. Web** (port 3000):

```sh
cd web && cp .env.example .env.local   # API_KEY must match api/.env; see the table below
pnpm install
pnpm auth:migrate                      # creates Better Auth's tables, as asset_management_auth
pnpm dev
```

Open http://localhost:3000, answer the questionnaire, create an account when you
submit, and you land on your result. Only you can open it. The account page (click
your email in the header) lists your past results under "My assessments" and has
"Delete my account".

**Settings for accounts** (required; never commit real values):

| Where | Variable | What it is |
|---|---|---|
| web | `BETTER_AUTH_SECRET` | Random, 32+ characters (`openssl rand -base64 32`). Signs session cookies and encrypts the token-signing keys in `auth.jwks`. Changing it signs everyone out and needs Better Auth's `BETTER_AUTH_SECRETS` rotation. |
| web | `BETTER_AUTH_URL` | The web app's public address, e.g. `http://localhost:3000`. Used for redirects and as the token issuer. |
| web | `AUTH_DATABASE_URL` | `postgres://asset_management_auth:…@localhost:5432/asset-management`: the auth login, not the API's. |
| api | `AUTH_JWKS_URL` | Where the API fetches the public keys, e.g. `http://localhost:3000/api/auth/jwks` (an internal address is fine). |
| api | `AUTH_ISSUER` | Must equal `BETTER_AUTH_URL`. |
| api | `AUTH_AUDIENCE` | Optional; `asset-management-api` (fixed by the web app). |
| api | `DATA_MASTER_KEY` | 32 random bytes in base64 (`openssl rand -base64 32`). Locks every customer's data key. **If it's lost, every customer's answers become unreadable**: keep it outside the database and its backups. Rotation: see [architecture § 12](docs/architecture.md#12-deleting-an-account-crypto-shredding). |

Deleting an account is complete everywhere once database backups from before it
have expired: keep backups no longer than 30 days, as the account page promises.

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
| `RATE_LIMIT_RESULTS_PER_MINUTE` | 60 | Result pages (and the account page's list of them) opened per client per minute |
| `RATE_LIMIT_EVENTS_PER_MINUTE` | 120 | `POST /api/events` per client per minute |
| `TRUST_PROXY` | unset | Set to `1` only behind a reverse proxy that puts the caller's address last in `X-Forwarded-For` (by setting or appending it). Then each IP gets its own allowance. Unset, everyone shares one. |
| `RATE_LIMIT_SHARED_MULTIPLIER` | 10 | When everyone shares one allowance: the per-minute limits are multiplied by this, and there is no daily cap |
| `AUTH_RATE_LIMIT_TEST_MULTIPLIER` | unset | **Test-only.** Multiplies Better Auth's sign-in and sign-up limit (3 per 10 s per address) for browser tests that sign up many accounts from one address; CI sets it. Never set it for real use: it weakens the guard against password guessing. The server logs a warning when it's set. |

Optional: set the same `STATS_TOKEN` (32+ random characters) in `api/.env` and
`web/.env.local` to turn on http://localhost:3000/stats, a page of usage and
failure counts, for people who aren't admins. You type the token once. Without
it, `/stats` is a 404 for everyone but admins.

### Make yourself admin

An admin sees http://localhost:3000/admin: whether each part is working (website,
API, database, fund prices, AI summary), the scorer and recommender versions, the
current settings (secrets only as "Set" or "Not set"), and the `/stats` numbers.
Admins also open `/stats` without the token. Everyone else gets a 404 for `/admin`.

The role can only be given or taken away from the server's command line, never
from the website. Sign up on the website first, then:

```sh
# Without Docker (in web/, uses AUTH_DATABASE_URL from .env.local)
pnpm admin:grant you@example.com
pnpm admin:revoke you@example.com
pnpm admin:list

# With Docker (next to docker-compose.yml, while the stack is up)
docker compose run --rm --no-deps web node scripts/admin.mts grant you@example.com
docker compose run --rm --no-deps web node scripts/admin.mts revoke you@example.com
docker compose run --rm --no-deps web node scripts/admin.mts list
```

It takes effect on your next page load: no restart, no signing out. Your account
page then shows "Open the admin page".

Emails aren't verified, so check it's really your account: the grant command
prints when the account was created. If that isn't when you signed up, revoke it.

**Tests:**

```sh
cd api && poetry run pytest            # ~900 tests; database tests skip if Postgres is unreachable
cd web && pnpm test                    # form validation against the shared cases
cd web && pnpm build && pnpm test:e2e  # Playwright; API mocked except the opt-in full-stack tests;
                                       # signs up a test user, so it needs the auth database
# E2E_FULL_STACK=1 pnpm test:e2e       # also submit for real (API + database running)
# E2E_FULL_STACK=1 E2E_BASE_URL=http://localhost:3000 \
#   E2E_ADMIN_COMMAND="docker compose exec -T web node scripts/admin.mts" pnpm test:e2e
#                                      # against docker compose, as CI does
#                                      # (set AUTH_RATE_LIMIT_TEST_MULTIPLIER=20 in .env)
# E2E_PORT=3200 ...                    # run the web server on another port (BETTER_AUTH_URL to match)
```

## CI

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every pull request
and every push to `main`, in three parallel jobs:

- **Web:** `pnpm lint`, `pnpm typecheck` and `pnpm test`.
- **API:** `pytest` with a Postgres service container, set up by the same
  `api/docker/migrate.sh` as Docker, so the database tests (row-level security,
  insert-only table) run instead of skipping. The job fails if they skip.
- **Browser tests:** writes a throwaway `.env` of random values (no OpenRouter key,
  so no AI summary), starts the whole app with `docker compose up --build --wait`,
  and runs the Playwright suite against it with `E2E_FULL_STACK=1`: real sign-ups,
  real submissions, one customer unable to open another's result, and the admin
  role granted and revoked with `scripts/admin.mts` inside the running web
  container. When it
  fails, the Playwright report and `docker compose logs` are uploaded as artifacts.

All the tests sign up from one address, so that job sets
`AUTH_RATE_LIMIT_TEST_MULTIPLIER` (test-only, off by default) to raise Better Auth's
limit of 3 sign-ins or sign-ups per 10 seconds per address.

## What I cut, why, and what's next

- **AI explains, it never decides.** The profile and portfolio come from tested,
  versioned rules. An AI model (via OpenRouter) only writes the optional "In plain
  words" summary from facts the code already calculated. Every number and fund in
  it is checked against the result before it's shown, and it's stored once so it
  never changes. It doesn't read the free-text notes. Next: use it to flag notes a
  person should look at (for example "I need this money for surgery next year"),
  never to change the score.
- **Accounts, kept small.** Email and password only, with no password reset and no
  email verification, because both need an email service. Each result belongs to
  the customer who submitted it; the database itself (row-level security) shows
  each customer only their own, and the API only believes a short signed token,
  not a header. Results saved before accounts existed stay stored but can't be
  opened by anyone in the app. Rate limits count a signed-in customer by their id;
  sign-in attempts are counted per address only behind a trusted proxy
  (`TRUST_PROXY=1`), otherwise in one shared allowance. Next: password reset and
  magic links with an email service, and sign-in with Google.
- **Deleting an account forgets the person, not the record.** Answers are locked
  with a key per customer; deleting the account deletes the key, so the stored
  answers become unreadable for good while the anonymous result (profile, scores,
  funds) stays for audit and statistics. Backups make that complete within 30 days.
- **Stats and an admin page.** `/stats` counts how far people get and what
  fails, from an insert-only event log that holds codes only, never answers or who
  it was. Admins (given the role by a server command, never the website) see it and
  `/admin`, a health, versions and settings page. A shared `STATS_TOKEN` still opens
  `/stats` for others. Next: an audit log of who granted what, and alerts when a
  health check fails.
- **Fund-list gaps are disclosed, not solved.**
  - There are no currency-hedged funds, so EUR and GBP customers carry US-dollar
    risk. The results page warns about it, prominently for cautious profiles.
  - There's no Sharia-compliant cash or gold fund, so those parts stay as plain
    cash.
  - SPSK is the only sukuk fund, so a Sharia portfolio's whole bond share is in
    one fund.

  Next: add hedged share classes and more Sharia funds to the list, and only
  then change the allocations.
