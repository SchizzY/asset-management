# Architecture

How a risk-profile assessment flows through Asset Management. GitHub renders these
diagrams natively. Scoring is described in [scoring_v2.md](scoring_v2.md) (and
[scoring.md](scoring.md) for v1), the portfolio in [recommendation.md](recommendation.md),
and accounts and erasure in [accounts-design.md](accounts-design.md) (sections 11
and 12 below summarise what was built).

## 1. End-to-end flow

```mermaid
flowchart TD
    subgraph FE["Browser: Next.js + React Hook Form + zod"]
        A["Part A: Capacity<br/>age, horizon, amounts, emergency fund,<br/>income, share of net worth, withdrawals"]
        B["Part B: Tolerance<br/>goal, reaction to 20% drop, max loss,<br/>portfolio A/B/C, experience"]
        C["Part C: Constraints<br/>base currency, exclusions, optional notes"]
        D["Review and confirm<br/>(double-click guard, one submit in flight)<br/>signed out: 'Sign in to see your result',<br/>draft kept"]
        A --> B --> C --> D
    end

    D -.->|"signed out"| SI["/sign-in, /sign-up<br/>Better Auth (email + password)<br/>HttpOnly session cookie"]
    SI -.->|"back to review"| D

    D -->|"POST /api/assessments<br/>(same origin)"| NX

    subgraph NS["Next.js server"]
        NX["Route handler: check Origin, session (401),<br/>rate limit per user, JSON, body ≤ 16 KB,<br/>add X-API-Key + 15-min signed token"]
        BA["Better Auth (in-process)<br/>sessions, EdDSA tokens, /api/auth/jwks"]
        NX --- BA
        RP["Results page /assessments/:id<br/>server-rendered; fixed copy keyed<br/>by stored codes, plus an optional<br/>AI summary streamed in last"]
        AP["Account page /account<br/>My assessments (server-rendered),<br/>Delete my account"]
    end

    NX -->|"POST /assessments<br/>X-API-Key + Bearer token"| G

    subgraph BE["Backend: FastAPI"]
        G["Header guard<br/>host, key, origin, content type,<br/>body read and size-checked (413)"]
        T["Token check (auth.py)<br/>EdDSA via JWKS, issuer, audience,<br/>expiry → user id, else 401"]
        V["Strict Pydantic validation<br/>(422 logs field names only)"]
        S["scoring_v2<br/>capacity C, tolerance T<br/>S = min(C,T) + ¼·|C − T|<br/>bands + hard limits → profile"]
        RE["recommendation_v1<br/>profile → sleeve weights,<br/>one ETF per sleeve, exclusions"]
        REC["Write ONE immutable row, owned by the user<br/>personal parts locked with the user's key<br/>6 s deadline"]
        GET["GET /assessments/:id<br/>stored row + fund figures"]
        LIST["GET /assessments<br/>own results, newest 50:<br/>id, date, profile, versions"]
        MD["Market data<br/>1y/3y return, volatility, drawdown<br/>4 s timeout, 15 min cache"]
        G --> T --> V --> S --> RE --> REC
        GET --> MD
    end

    X["curl / scripts / other sites"] -.->|"401 no key / 403 origin"| G

    U[("universe.json<br/>232 ETFs")] --> RE
    YF{{"yfinance 1.7.0"}} -->|"live"| MD
    SN[("snapshot.json")] -->|"per-ticker fallback"| MD

    REC --> DB[("Postgres<br/>API login: SELECT + INSERT only<br/>row-level security: own rows only<br/>triggers block UPDATE/DELETE/TRUNCATE")]
    BA --> ADB[("Postgres auth schema<br/>login asset_management_auth")]
    T -.->|"public keys, cached"| BA
    RP -->|"GET + X-API-Key + Bearer token"| GET
    GET --> DB
    AP -->|"GET + X-API-Key + Bearer token"| LIST
    LIST --> DB
```

Prices are fetched when a result is read, not when it is submitted: a live
Yahoo call can take several seconds, and the submission must fit its 6 s
deadline. The stored portfolio never changes; only the figures shown beside it
are current (or, if Yahoo is unavailable, the snapshot's, labelled as such).

## 2. A submission over time

```mermaid
sequenceDiagram
    actor C as Customer
    participant UI as Browser
    participant NX as Next server
    participant API as FastAPI
    participant DB as Postgres
    participant Y as yfinance / snapshot

    C->>UI: Fill in 3 parts (draft saved in browser)
    opt signed out
        C->>UI: "Sign in to see your result"
        UI->>NX: sign in / sign up (Better Auth), back to review, draft intact
    end
    C->>UI: Confirm on review screen
    UI->>NX: POST /api/assessments (session cookie)
    NX->>NX: Origin, session (else 401), per-user limit, content type, 16 KB cap
    NX->>NX: Better Auth signs a 15-minute token (sub = user id, nothing else)
    NX->>API: POST /assessments + X-API-Key + Bearer token
    API->>API: Header guard, token check, strict validation
    API->>API: Score (scoring_v2), then recommend (recommendation_v1)
    API->>DB: every transaction: set app.user_id (row-level security)
    API->>DB: the user's data key (created on first submit)
    API->>DB: INSERT one row: readable parts + locked personal part + seal
    DB-->>API: assessment id
    API-->>NX: 201 + id, profile, reasons
    NX-->>UI: 201
    UI->>C: Navigate to /assessments/:id
    UI->>NX: GET page
    NX->>API: GET /assessments/:id + X-API-Key + Bearer token
    API->>DB: SELECT row (another user's id: 0 rows → 404)
    API->>API: open the personal part with the user's key
    API->>Y: Figures for the chosen ETFs (4 s, cached 15 min)
    Y-->>API: live, or snapshot per ticker
    API-->>NX: profile, reasons, binding limit, portfolio, figures + source
    NX-->>C: Results page (skeleton while it streams)
```

## 3. The "In plain words" AI summary

```mermaid
sequenceDiagram
    participant RP as Results page
    participant API as FastAPI
    participant DB as Postgres
    participant OR as OpenRouter (Claude Haiku 5.5)

    RP->>API: GET /assessments/:id/summary (after the rest of the page)
    API->>DB: stored summary for this id?
    alt already written
        DB-->>API: text, model, prompt version
    else first time
        API->>API: facts from the stored result (no notes, amounts,<br/>age, exclusions or user details)
        API->>OR: system prompt + facts (25 s limit)
        OR-->>API: 3 sentences
        API->>API: check: every number and ticker is in the facts,<br/>no buy/sell or forecast wording, length
        API->>DB: INSERT once (insert-only, with model, prompt version, facts)
    end
    API-->>RP: text, or nothing → the section is left out
```

The model explains a result that is already final; it can't change the profile
or the funds. If OpenRouter is down, the key is missing, or the answer fails the
check, nothing is stored or shown, and a later visit can try again.

The system prompt is a file, one per version: `api/app/prompts/summary_v2.md`
(the name is `PROMPT_VERSION`). A released version is never edited; a new prompt is
a new file, so every stored summary still names the exact prompt that wrote it.

## 4. When something is down

```mermaid
sequenceDiagram
    participant UI as Browser
    participant NX as Next server
    participant API as FastAPI
    participant DB as Postgres

    UI->>NX: POST /api/assessments
    NX->>API: POST /assessments
    API->>DB: connect (2 s) / query (3 s) / pool wait (2 s)
    alt refused
        DB--xAPI: connection refused (ms)
    else silent (packets dropped)
        DB--xAPI: no reply → 6 s request deadline fires
        API->>API: terminate broken connection<br/>(never wait on asyncpg's cancel)
    end
    API->>API: log "database unavailable … (ErrorType)"<br/>no URL, no password
    API-->>NX: 503 + Retry-After: 5
    NX-->>UI: 502 "please try again"
    Note over UI: Answers stay in the saved draft; Submit again works
    Note over API,DB: Next request after recovery → 201, no restart
```

- **Yahoo down or slow:** each ticker falls back to `snapshot.json`; the page
  says the figures are saved ones and from when. A failed provider never fails a
  submission or a result (and is not retried for 60 s).
- **API down when a result is opened:** the page shows "We couldn't load your
  result just now" with a Try again button. Unknown ids get a not-found page.

## 5. What goes into the immutable record

```mermaid
flowchart LR
    R["assessments row<br/>(one INSERT, never changed)<br/>user_id, created_at, input_version"]
    R --> P["personal (locked, AES-256-GCM, user's key)<br/>answers as submitted, age, points per answer,<br/>amounts per line, exclusion codes"]
    R --> W["scoring (scoring_version), readable<br/>C, T, S, band, cut-offs, every limit<br/>that fired, binding limit, profile"]
    R --> O["recommendation (recommendation_version), readable<br/>targets variant, one line per sleeve:<br/>ETF, weight, notes; currency, limits used"]
    R --> H["sealed_sha256<br/>over the row as written"]
    R -.-> D["Not stored: market figures<br/>fetched on read, shown with<br/>source + date"]
```

`inputs` is `{}` on new rows: the answers exist only inside `personal`
(`api/app/services/personal.py` lists every field). With the user's key the API merges the two
back, so the stored record still equals a fresh `to_record()`.

Database checks (added `NOT VALID`, so they bind new rows only) require every
new row to carry a profile matching its scoring record, a portfolio matching
its profile, an owner (`assessments_owned`) and its answers locked, not in plain
text (`assessments_personal_locked`). Re-running the same scorer version on the
stored inputs (opened with the key) gives the stored profile; tests check this for
both scoring and recommendation.

## 6. Who can change what

| Login | Used by | Can |
|---|---|---|
| `asset_management` (owner) | migrations (`MIGRATIONS_DATABASE_URL`), `scripts/rotate_master_key.py` | everything except what the triggers refuse; bypasses row-level security, so the API refuses to run as it |
| `asset_management_app` | the API (`DATABASE_URL`) | `SELECT` and `INSERT` on its tables, `DELETE` on `user_keys` only, all limited by row-level security to the signed-in user's rows; no rights on `auth` |
| `asset_management_auth` | Better Auth in the Next server (`AUTH_DATABASE_URL`) | owns the `auth` schema (users, sessions, credentials, signing keys); no rights on `public` |

- The **API** logs in as `asset_management_app` (`api/scripts/create_app_role.sql`; later
  tables get `SELECT` and `INSERT` through default privileges). It **refuses** a
  login that row-level security doesn't apply to (the owner, a superuser or a
  `BYPASSRLS` role): at startup, and on every new pooled connection (`api/app/db/session.py`).
- Even the owner can't `UPDATE`, `DELETE` or `TRUNCATE` assessments, their
  AI summaries or events: triggers reject them.
- The browser never sees the API key; it only talks to the Next server, which
  adds it.
- The form and the API validate against the same shared cases
  (`contracts/assessment-validation.json`), so they accept exactly the same answers.

## 7. Health checks

Both are open without the API key, for Docker and monitoring. They return short
codes only (no hosts, URLs, versions or error text), never call Yahoo or
OpenRouter, and are cheap enough to poll every few seconds. The field names and
codes are a stable contract (the /stats page reads them); add codes, don't rename.

**API `GET /health`** (`api/app/routers/health.py`, checks in `api/app/controllers/health.py`). The header guard skips only the key
check, for `GET` on exactly `/health`; host and origin checks still apply.

```json
{"status": "ok", "checks": {"database": "ok", "market_data": "live", "ai_summary": "ready"}}
```

| field | codes | meaning |
|---|---|---|
| `status` | `ok` / `degraded` / `down` | `down` (HTTP 503) only when the database is; `degraded` (200) when any figures come from the snapshot (`mixed` or `snapshot`) or the AI summary is cooling down |
| `database` | `ok` / `down` | `SELECT 1` within `DB_CONNECT_TIMEOUT` (2 s); reused for 2 s, one check at a time |
| `market_data` | `live` / `mixed` / `snapshot` / `unknown` | what the last attempt to reach Yahoo gave: live figures for every ticker, for some, or none (error, timeout, empty answer or cooldown); `unknown` before the first |
| `ai_summary` | `ready` / `cooling_down` / `not_configured` | no `OPENROUTER_API_KEY` is `not_configured`, which is not a fault |

**Web `GET /api/health`** calls the API's `/health` (2 s timeout) and is always
200 while Next.js answers, so an API outage doesn't restart the web container.

```json
{"status": "ok", "checks": {"web": "ok", "api": "ok"}}
```

`api` is the API's `status` (`ok` / `degraded` / `down`), `unreachable` (no
answer, timeout, or not our API), or `not_configured` (no `API_URL`); `status`
is `ok` only when `api` is.

## 8. Security headers

- **Every response** (`web/next.config.ts`): `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`,
  a `Permissions-Policy` that turns off camera, microphone, location and similar,
  and, in production builds, `Strict-Transport-Security` (browsers ignore it over
  plain http, so `http://localhost` still works).
- **Pages** (`web/src/proxy.ts`): a Content-Security-Policy with a fresh random
  nonce per request. Only scripts carrying that nonce run (`'strict-dynamic'`
  lets them load Next's other chunks); everything else defaults to this site
  only, nothing can frame the app, and the browser can only call this server.
  Inline styles are allowed (React sets bar widths with `style`); `'unsafe-eval'`
  only in `next dev`.
- **The cost:** Next can only put the nonce on scripts when it renders a page for
  a request. So the root layout calls `connection()`, and no page is prerendered
  any more: each visit renders on the server (a few ms here). The results page
  still streams the same way. Hashes can't replace the nonce, because the results
  page's inline scripts contain per-request data. Next's experimental SRI option
  covers script files only, not those inline scripts.
- `web/e2e/test.ts` fails any browser test that logs a CSP violation;
  `web/e2e/security-headers.spec.ts` checks the headers and that every script in
  the HTML carries the nonce.

## 9. Rate limits

The Next server is the only door the browser uses, so the limits live there
(`web/src/lib/rate-limit.ts`). They are fixed windows held in memory:

- **Submitting** (`POST /api/assessments`): 10 a minute and 50 a day per client.
  The answer is a `429` with `Retry-After`. Every response from this route also
  carries `RateLimit-Limit`, `RateLimit-Remaining` and `RateLimit-Reset`. The
  form says "Too many tries. Please wait a minute and try again." and keeps the
  draft.
- **Opening a result**: 60 a minute. The page is a server component that has
  already started streaming with a `200` when the data is fetched, so it can't
  answer `429`. It shows a "Please wait a minute" message with a Try again button
  instead. The check sits in `getAssessment`, so it counts one per page view,
  whether the visit is a full load or an in-app navigation. The account page's
  "My assessments" list (`listAssessments`) counts against the same limit, one
  per view, and says "Please wait a minute" in place of the list.
- **Events** (`POST /api/events`): a ready-made limit of 120 a minute.

All four numbers can be changed with environment variables (see [operations.md](operations.md#rate-limits)).

**Who is "a client".** Next 16 doesn't tell route handlers or pages the caller's
network address. `next start` copies it into the `X-Forwarded-For` header, but
only if the request didn't already have one, so a caller can write anything
there. So:

- With `TRUST_PROXY=1` (only behind a reverse proxy we run, which sets the
  header to the address it saw, or adds that address to the end), each client
  is counted by the last address in it.
- Without it, nothing the server sees can be trusted, and everyone shares one
  allowance. So that one busy person can't lock everyone out, the shared
  allowance has only the per-minute limits, 10 times larger
  (`RATE_LIMIT_SHARED_MULTIPLIER`), and no daily cap. The server logs a warning
  the first time it falls back to it.
- A signed-in user is counted by their user id instead, wherever they connect
  from: submitting and opening results always are, since both need sign-in.
- Better Auth's own limit on sign-in and sign-up (3 tries per 10 s) follows the
  same rule. It reads the address from a header only the auth route sets
  (`web/src/lib/server/client-ip.ts`): the trusted address with `TRUST_PROXY=1`,
  otherwise none, and then everyone shares one allowance, 10 times larger. By
  default it would read `X-Forwarded-For`, which a client can set to a new
  address for every guess.
- **Test-only:** `AUTH_RATE_LIMIT_TEST_MULTIPLIER` multiplies that Better Auth
  limit. CI's browser tests sign up a dozen accounts in seconds from one address,
  so CI sets it to 20; unset, it is 1. The server logs a warning when it's set.

Counters live in one process and reset when it restarts. That's enough for one
server and about 50 users. Running several copies would need a shared store,
such as Redis or Postgres.

## 10. Events and the /stats page

An `events` table (migration 0005) records what happened, so `/stats` can show how
far people get and where things fail. It holds **codes only**: a type, an optional
visit id, and a small `data` object (a profile, a limit code, a part letter, an HTTP
status, a summary reject category, a market data source). Never answers, notes, a
user id, an email or anything about a person. Since accounts, no assessment id
either: it would tie an event back to a customer (the column stays, unwritten; a
test pins this). Events have no row-level security and survive account deletion,
so `/stats` keeps counting deleted customers' submissions. The database enforces an allow-list
of types and a 256-byte cap on `data`; there is no foreign key, so an event never
blocks the record it describes.

| Event | Written by | Data |
|---|---|---|
| `questionnaire_started`, `step_completed`, `review_opened` | browser → `POST /api/events` (Next: Origin check, 1 KB cap, allow-list) → `POST /events` | part `A`/`B`/`C` |
| `submitted` | `POST /assessments` | profile, binding limit code |
| `submit_failed` | the 422 and 503 handlers, for `POST /assessments` | status |
| `summary_shown` / `summary_rejected` / `summary_unavailable` | `GET /assessments/:id/summary` | reject category |
| `market_data` | `GET /assessments/:id` | `live`, `snapshot`, `mixed`, `unavailable` |

The **visit id** is a random uuid kept with the questionnaire draft in the browser
and sent as `X-Visit-Id` on submit, so the funnel counts visits, not clicks.

**Logging never breaks or slows the app.** Server events are written after the
response has been sent (FastAPI background tasks), each in its own short session
with a 2 s limit, so the submit's 6 s deadline is untouched. A failed write is
logged at warning and dropped. The browser fires its events without waiting and
never shows an error from them.

`GET /stats?days=7|30` (all time without `days`) is plain `count`/`GROUP BY` SQL.
It needs the API key, like every route, and either an `X-Stats-Token` header or
an admin token (§ 13).

**Access.** Admins (§ 13) get straight in. For anyone else, one shared
`STATS_TOKEN`, set to the same value for the website and the API. Either way the API
reads `/stats` through a session with no user set, which row-level security shows
no assessments at all:

- unset: `/stats` is a 404 for everyone but admins. The Next proxy (`web/src/proxy.ts`) checks this before
  the page renders, because a page that has started streaming can't return a 404;
- the page asks for the token once, through a Server Action that compares it in
  constant time and keeps it in an `httpOnly`, `SameSite=Strict` cookie scoped to
  `/stats` for 8 hours (`Secure` over https). That is the simplest option that keeps
  the token out of URLs, history, logs and page scripts. A query-string token would
  leak into all of those, and Basic auth can't be signed out of;
- the Next server, not the cookie, sends the token to the API, which checks it again.

## 11. Accounts

Customers sign up with email and password through **Better Auth 1.7.29**, which runs
inside the Next server (`web/src/lib/auth.ts`, `auth-options.ts`). No display name is
asked for, so the email is the only personal detail it keeps. There is no password
reset (it would need an email service), and the sign-in page says so.

- **Sessions:** an `HttpOnly`, `SameSite=Lax` cookie (`Secure` in production),
  7 days, checked against `auth.session` on every use (no cookie cache), so signing
  out takes effect at once.
- **Gating:** anyone can fill in the questionnaire. Submitting needs a session (the
  route answers 401; the review button reads "Sign in to see your result" and comes
  back with the draft intact). A result page sends a signed-out visitor to
  `/sign-in?next=…`; `next` must be a path on this site.
- **The API learns who the user is from a token, not a header we trust.** For each
  call the Next server asks Better Auth for a 15-minute EdDSA token carrying only
  `sub`, `iss`, `aud` (`asset-management-api`), `iat` and `exp`, and sends it as
  `Authorization: Bearer` next to the API key. `api/app/core/auth.py` checks the signature
  against `/api/auth/jwks` (fetched on first use, cached, one refetch on an unknown
  key id), the issuer, the audience and the expiry, with the algorithm fixed to
  EdDSA. A leaked API key alone can't impersonate anyone. Tokens never reach the
  browser: they're minted in-process, and Better Auth's `/api/auth/token` route is
  switched off (`disabledPaths`).
- **Row-level security** (migration 0006): `api/app/db/session.py` sets `app.user_id` at the
  start of every transaction (`after_begin`; local to the transaction, so a pooled
  connection never carries it to the next request). The policies show the API
  login only rows whose `user_id` matches, for assessments and, through a join,
  their AI summaries; an insert for anyone else is refused. Another user's id is a
  404, the same as an id that doesn't exist. Rows from before accounts have no
  owner and can't be opened in the app.
- **My assessments** (`/account`): `GET /assessments` lists the caller's own results,
  newest first, at most 50: id, date, profile and the scoring and recommendation
  versions. Row-level security does the filtering, as for a single result; the
  query reads only those readable columns, never the locked part. Rows a single
  GET would answer 404 for are left out: rows with no stored result, and, once a
  customer is erased, their locked rows (an erased user gets an empty list, not a
  410: only submitting is refused). The Next server calls it with the same token
  and counts it against the results rate limit; if it fails, the account page says
  so and still offers "Delete my account".
- The AI summary's facts never include the user, and a test pins their keys.

## 12. Deleting an account (crypto-shredding)

An assessment is permanent, yet a customer may ask us to delete their data. Both
hold because each customer's personal answers are **locked with their own key**, and
deleting the account throws the key away (`api/app/core/crypto.py`, `personal.py`,
`vault.py`; migrations 0007 and 0008).

- `DATA_MASTER_KEY` (API only, never in the database) wraps a random 32-byte data
  key per customer, stored in `user_keys`. Each row's personal part is AES-256-GCM
  with that key, bound to the row id and user id, so it can't be moved to another
  row. The database never sees a key or a plain answer.
- **Delete my account** (`/account`): the customer re-enters their password. Better
  Auth's `beforeDelete` calls `DELETE /me/data-key` with their token, and only if
  that succeeds deletes the login, its sessions and its credentials.
- Erasure also records the user id in `erased_users`, and creating or erasing a
  key takes a per-user lock, so a submit still in flight (another tab, or a token
  minted just before) gets a 410 instead of a fresh key that nothing would erase.
- After that, their rows are unchanged (`sealed_sha256` still matches) but the
  answers, age and amounts are unreadable to everyone, including the owner and
  anyone holding a database copy. The profile, scores, limits and funds stay
  readable for audit and statistics, with nothing left linking them to a person.
  Their results are a 404; the AI summary rows and the events stay.
- **Backups:** a backup from before the deletion still holds the wrapped key, which
  the master key opens. Deletion is complete when those backups expire, so keep
  database backups no longer than **30 days**, as the account page states.
- **Rotating the master key:** set the new key with `DATA_MASTER_KEY_VERSION=<n+1>`
  and keep the old one as `DATA_MASTER_KEY_V<n>`, restart, run
  `api/scripts/rotate_master_key.py` as the owner (it re-wraps `user_keys` only),
  then drop the old key. If the master key is lost, every customer's answers are
  unreadable.

## 13. Admins and the /admin page

**The role.** One table, `auth.admins` (`user_id` → `auth.user`, deleted with the
account), created by `pnpm auth:migrate` (`web/src/lib/admin/schema.ts`). Better
Auth doesn't know it exists, so none of its HTTP endpoints can read or change it.
Better Auth's own admin plugin was left out on purpose: it adds browser-reachable
set-role, ban and impersonate endpoints this app doesn't need. The only way to
grant or revoke is `web/scripts/admin.mts` on the server (`pnpm admin:grant`,
`admin:revoke`, `admin:list`, or the `docker compose run` form in [operations.md](operations.md#make-yourself-admin)),
which logs in as `asset_management_auth`.

**Checked on every request, server-side.** `currentAdmin` (`web/src/lib/admin/role.ts`)
looks up the session and then the table, with no cache, so a revoke works on the
next page load. A failed lookup counts as "not an admin".

- The Next proxy (`web/src/proxy.ts`) answers 404 to `/admin` for anyone who isn't
  an admin, signed in or not, before the page starts streaming (prefetches
  included). The page checks again and renders the not-found page if the proxy
  was somehow bypassed.
- `/stats`: admins skip the token form; the proxy's 404 when `STATS_TOKEN` is unset
  now applies to non-admins only.

**How the API knows.** The API can't read `auth` (separate logins), so the Next
server proves it. Right after `currentAdmin` succeeds it mints a 60-second token
with Better Auth's in-process `signJWT` (server-only: it has no HTTP route), same
signing key as customers' tokens, but audience `asset-management-admin` instead of
`asset-management-api`. `api/app/core/auth.py`'s `current_admin` checks it like a customer token
(EdDSA signature, issuer, expiry, `sub`) but with that audience. The audiences keep
the two apart: a customer's token is refused as an admin's and the reverse. A
leaked API key alone is not enough; nothing a browser can reach mints either kind.

| API route | Needs |
|---|---|
| `GET /admin/status` | API key + admin token (403 without) |
| `GET /stats` | API key + admin token, or API key + `X-Stats-Token`. A request that sends an `Authorization` header is judged on it alone |

**What `/admin` shows** (`web/src/components/admin/admin-view.tsx`):

- **Health:** website, API, database, fund prices (live or saved, with when Yahoo
  last answered and when we last fell back) and the AI summary (on or off, when
  the model last answered or failed, and the failure's kind, never its text). The
  times are held in the API's memory, so they start again at each restart. Like
  `/health`, nothing here calls Yahoo or OpenRouter.
- **Versions:** scorer, recommender, AI summary prompt, questionnaire format.
- **Settings:** the public address and whether the API's `AUTH_ISSUER` matches it,
  `TRUST_PROXY`, the rate limits, the API's allowed hosts and origins, the AI model.
  `STATS_TOKEN` (web and API) and `OPENROUTER_API_KEY` are only "Set" or "Not set".
- **Usage:** the `/stats` view.

Never shown: a secret's value, database URLs, anyone's answers, emails or other
per-user data. The Playwright test reads every secret in `.env.local` and checks
that none is in the page's HTML.

## 14. API code layout

`api/app/`, run as `uvicorn app.main:app` from `api/`:

| Folder | What's in it |
| --- | --- |
| `main.py` | The FastAPI app: routers, error handlers (422 without echoed values, 503 when the database is down), middleware. |
| `routers/` | HTTP only, one file per area: paths, parameters, status codes. `assessments.py` (`/assessments`, `/me/data-key`), `stats.py` (`/stats`, `/events`), `health.py` (`/health`, `/admin/status`, `/`). |
| `controllers/` | What each route does: load the row, check access or erasure, call the services, build the response. |
| `services/` | The business logic: `scoring.py`, `recommendation.py`, `market_data.py`, `summary.py`, `events.py`, `stats.py` (the /stats SQL), `vault.py` and `personal.py` (the locked personal part). |
| `prompts/` | The AI summary's system prompt, one file per version. |
| `db/` | `models.py` (tables) and `session.py` (engine, per-request sessions, row-level security). |
| `schemas/` | Request and response models (pydantic). |
| `core/` | `config.py` (settings), `auth.py` (tokens), `security.py` (API key and header guard), `crypto.py` (keys). |

Migrations (`api/migrations/`), scripts (`api/scripts/`) and tests (`api/tests/`)
sit beside `app/`.
