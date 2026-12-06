# Operations

Running Asset Management without Docker, its settings, health checks, rate limits, the
`/stats` and `/admin` pages, tests and CI. The Docker quick start is in the
[README](../README.md#quick-start).

## Running without Docker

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
cd api && poetry run uvicorn app.main:app --env-file .env --port 8001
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

## Settings for accounts

Required; never commit real values.

| Where | Variable | What it is |
|---|---|---|
| web | `BETTER_AUTH_SECRET` | Random, 32+ characters (`openssl rand -base64 32`). Signs session cookies and encrypts the token-signing keys in `auth.jwks`. Changing it signs everyone out and needs Better Auth's `BETTER_AUTH_SECRETS` rotation. |
| web | `BETTER_AUTH_URL` | The web app's public address, e.g. `http://localhost:3000`. Used for redirects and as the token issuer. |
| web | `AUTH_DATABASE_URL` | `postgres://asset_management_auth:…@localhost:5432/asset-management`: the auth login, not the API's. |
| api | `AUTH_JWKS_URL` | Where the API fetches the public keys, e.g. `http://localhost:3000/api/auth/jwks` (an internal address is fine). |
| api | `AUTH_ISSUER` | Must equal `BETTER_AUTH_URL`. |
| api | `AUTH_AUDIENCE` | Optional; `asset-management-api` (fixed by the web app). |
| api | `DATA_MASTER_KEY` | 32 random bytes in base64 (`openssl rand -base64 32`). Locks every customer's data key. **If it's lost, every customer's answers become unreadable**: keep it outside the database and its backups. Rotation: see [architecture § 12](architecture.md#12-deleting-an-account-crypto-shredding). |

Deleting an account is complete everywhere once database backups from before it
have expired: keep backups no longer than 30 days, as the account page promises.

## Health checks

No key needed; short status codes only, never hosts or errors:

```sh
curl -s localhost:8001/health      # API: 200 ok/degraded, 503 when the database is down
curl -s localhost:3000/api/health  # web: 200 while it serves, plus whether the API answers
```

See [architecture § 7](architecture.md#7-health-checks) for the fields.

## Rate limits

Optional settings for the web server (in `web/.env.local`; defaults shown). How
they work: [architecture § 9](architecture.md#9-rate-limits).

| Variable | Default | What it limits |
|---|---|---|
| `RATE_LIMIT_SUBMIT_PER_MINUTE` | 10 | Submissions per client per minute |
| `RATE_LIMIT_SUBMIT_PER_DAY` | 50 | Submissions per client per 24 hours |
| `RATE_LIMIT_RESULTS_PER_MINUTE` | 60 | Result pages (and the account page's list of them) opened per client per minute |
| `RATE_LIMIT_EVENTS_PER_MINUTE` | 120 | `POST /api/events` per client per minute |
| `TRUST_PROXY` | unset | Set to `1` only behind a reverse proxy that puts the caller's address last in `X-Forwarded-For` (by setting or appending it). Then each IP gets its own allowance. Unset, everyone shares one. |
| `RATE_LIMIT_SHARED_MULTIPLIER` | 10 | When everyone shares one allowance: the per-minute limits are multiplied by this, and there is no daily cap |
| `AUTH_RATE_LIMIT_TEST_MULTIPLIER` | unset | **Test-only.** Multiplies Better Auth's sign-in and sign-up limit (3 per 10 s per address) for browser tests that sign up many accounts from one address; CI sets it. Never set it for real use: it weakens the guard against password guessing. The server logs a warning when it's set. |

## The /stats page

`/stats` counts how far people get and what fails, from an insert-only event log
that holds codes only, never answers or who it was
([architecture § 10](architecture.md#10-events-and-the-stats-page)).

Admins open it directly. For anyone else, set the same `STATS_TOKEN` (32+ random
characters) in `api/.env` and `web/.env.local` to turn on
http://localhost:3000/stats. You type the token once. Without it, `/stats` is a
404 for everyone but admins.

## Make yourself admin

An admin sees http://localhost:3000/admin: whether each part is working (website,
API, database, fund prices, AI summary), the scorer and recommender versions, the
current settings (secrets only as "Set" or "Not set"), and the `/stats` numbers.
Admins also open `/stats` without the token. Everyone else gets a 404 for `/admin`.
How it is built: [architecture § 13](architecture.md#13-admins-and-the-admin-page).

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

**Next:** an audit log of who granted what, and alerts when a health check fails.

## Tests

The [Makefile](../Makefile) wraps the common commands; CI runs the same targets.
`make help` lists them: `up`, `down`, `test` (`test-api` + `test-web`), `check`
(lint and types), `e2e` (browser tests against the running Docker app, as CI)
and `admin EMAIL=...`. Without a global pnpm, pass `PNPM="npx -y pnpm@12.25.1"`.
The plain commands:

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

[`.github/workflows/ci.yml`](../.github/workflows/ci.yml) runs on every pull request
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
  container. When it fails, the Playwright report and `docker compose logs` are
  uploaded as artifacts.

All the tests sign up from one address, so that job sets
`AUTH_RATE_LIMIT_TEST_MULTIPLIER` (test-only, off by default) to raise Better Auth's
limit of 3 sign-ins or sign-ups per 10 seconds per address.
