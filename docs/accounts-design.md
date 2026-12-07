# Accounts design (CAP-22)

Status: **approved 2026-12-04 and built** (CAP-22 and CAP-27, with every
recommendation in sections 8 and 10.9 accepted). The design is kept as written;
[architecture.md](architecture.md) sections 11 and 12 describe what was built,
including the small differences.

Goal: a customer signs in and can only ever see their own assessments, and
the database itself enforces that, not just our code.

Some words used below:

- **Session cookie:** a small random value the browser keeps after signing in,
  so it doesn't have to send the password again on every page.
- **Signed token (JWT):** a short note saying "this is user X, valid for 15
  minutes", signed with a private key. Anyone holding the public key can check
  the signature, but only the signer can write a new note.
- **JWKS:** the published list of public keys used to check those signatures.
- **Row-level security (RLS):** a Postgres feature that hides and blocks table
  rows according to a rule. Even a query with a bug in it can only see the rows
  the rule allows.

## 1. Recommendation

1. Customers sign up with **email and password** through **Better Auth 1.7.29**,
   which runs inside the Next server. Its tables go in a separate `auth` schema in
   the same Postgres database, under their own database login.
2. For each request, the Next server asks Better Auth for a **15-minute signed
   token** and sends it to FastAPI with the API key. FastAPI checks the token
   with **PyJWT**. A leaked API key on its own can't impersonate anyone.
3. A new migration adds an **owner (`user_id`)** to each assessment. Old rows keep
   no owner. **Row-level security** then lets the API read and insert only the
   current user's rows. The AI summaries inherit the same rule.
4. FastAPI tells Postgres who the user is at the **start of every transaction**,
   with a hook in `api/db.py`. If no user is set, every query returns nothing, so
   the customer gets a 404.
5. Scoring, recommendations, immutability and the AI summary stay as they are.
   No personal details reach the API or the AI.

**Effort: about 16 hours (14–18).** Better Auth and the sign-in pages take about
5 h, page gating and token forwarding 2 h, FastAPI token checks 2 h, the
migration, RLS and session hook 3 h, tests 3 h, and docs and Docker 1 h. The
breakdown is in section 7.

### What I checked by running it and what I only read

Section 4's RLS policies and section 3's token flow were **run** on a throwaway
Postgres 16 VM, which is now destroyed. The run used Better Auth 1.7.29 from npm,
PyJWT 2.15 and SQLAlchemy 2.1 with asyncpg. Statements marked *(verified)* come
from that run. The rest comes from the Better Auth docs and the repo code
*(read)*.

## 2. Better Auth in Next

### Sign-in method

| | Email + password | Magic link (emailed link) | Google |
|---|---|---|---|
| Needs an outside service | No | Yes: an email sender such as Resend or SES | Yes: a Google Cloud OAuth app (client id + secret) |
| Works offline / in Docker locally | Yes | Only with a fake mailbox | No (Google must reach our callback URL) |
| Password reset | Needs email too (see section 8) | n/a | n/a |
| Setup effort | Lowest | +2–3 h | +2 h, plus a Google console setup |

**Recommendation: email + password.** It's the only option that needs nothing
outside our stack. Better Auth hashes passwords with scrypt and requires 8 to 128
characters *(read)*. It rate-limits sign-in to 3 tries per 10 seconds in
production *(read)*. We can add Google or magic link later without changing
anything else in this design. They only change how the session starts.

Email verification stays **off**. We never send anything to the address, so an
unverified email only means the login name might not be a real inbox.

### Where its tables live: the `auth` schema

Supported. The docs list two ways *(read)*, and I ran the second *(verified)*:

- `database.schemaName: "auth"` with a Kysely dialect, or
- a `pg` Pool with `options: "-c search_path=auth"`.

With the second, Better Auth's own migration created `auth.user`,
`auth.session`, `auth.account`, `auth.verification` and `auth.jwks`, and
nothing in `public` *(verified)*.

Setup:

- A new login, **`asset_management_auth`**, owns the `auth` schema. Only Better Auth uses
  it.
- `asset_management_app` (the API) gets **no** rights on `auth`. In the prototype,
  `SELECT * FROM auth."user"` as `asset_management_app` returned "permission denied for
  schema auth" *(verified)*.
- `asset_management_auth` gets no rights on `public`, so the two halves can't read each
  other's tables.
- Better Auth creates and updates its own tables with its migrate step:
  `npx auth@latest migrate` *(read)*, or `getMigrations()` from
  `better-auth/db/migration` *(verified)*. Alembic keeps managing `public`.

User ids are 32-character random strings such as `GfhdzRodbrwH…`, not UUIDs
*(verified)*. That's why `user_id` below is `text`.

### Session cookies

- Cookie `better-auth.session_token`: `HttpOnly`, `SameSite=Lax`, and `Secure` in
  production *(verified HttpOnly and Lax; read Secure)*. Page scripts can't read
  it, and other sites can't send it with a form post.
- A session lasts 7 days and renews once a day while in use *(read)*.
- Leave Better Auth's cookie cache **off**, which is the default. Every check then
  hits the `auth.session` table, so signing out takes effect at once. At around
  50 users the extra query costs nothing noticeable.
- Next pieces *(read)*:
  - a catch-all route `web/src/app/api/auth/[...all]/route.ts` with
    `toNextJsHandler(auth)`;
  - `nextCookies()` as the last plugin, so server actions can set cookies;
  - `auth.api.getSession({ headers: await headers() })` in server code.
- Next 16 renamed `middleware.ts` to `proxy.ts`. Better Auth's docs call a
  cookie-only check there "not secure", so we skip `proxy.ts` and check the
  session in the two places that matter. Per `web/AGENTS.md`, read
  `node_modules/next/dist/docs/` before writing this.

### Which pages need sign-in

| Page / route | Signed out | Signed in |
|---|---|---|
| `/` home | as today | as today, header shows "Sign out" |
| `/questionnaire` filling in | allowed; the draft stays in the browser (`localStorage`) as today | as today |
| Review → **Submit** (`POST /api/assessments`) | the button reads "Sign in to see your result" and goes to `/sign-in?next=/questionnaire`. After sign-in the review screen comes back with the draft intact. The route itself answers 401 if called anyway. | submits |
| `/assessments/:id` | redirect to `/sign-in?next=/assessments/:id` | own result → shown; anyone else's id → the existing not-found page |
| `/sign-in`, `/sign-up` | new pages: email, password, and a link to the other page | redirect to `/` |

A signed-out visitor can see the home page and the whole questionnaire. They
can't submit it or open any result. A signed-in user who opens someone else's
link sees "not found", the same page as for an id that doesn't exist. That way the
page doesn't reveal whether the result exists.

## 3. How FastAPI learns who the user is

Today FastAPI only knows "this came from our Next server", because of the API key.
Now it also needs "on behalf of which user".

### Option A: an `X-User-Id` header

The Next server checks the session and adds `X-User-Id: <id>` next to the API key.

- For: about 1 hour less work and no new library.
- Against: the API key becomes a master key. Anyone who gets it, for example from
  a leaked `.env`, a log or a misconfigured container, can send any user id and
  read that person's results. RLS still runs, but it trusts whatever id it's
  given, so it protects nothing in that case.

### Option B: Better Auth's JWT plugin (recommended)

The Next server calls `auth.api.getToken({ headers })` in-process *(verified)*.
It gets a token signed with an Ed25519 private key (EdDSA), valid for 15 minutes
*(verified: `exp − iat` = 900 s)*. Next sends it as `Authorization: Bearer
<token>` next to the API key. FastAPI checks that:

- the signature is valid against the public keys at `/api/auth/jwks`
  *(verified)*;
- the issuer is our `BETTER_AUTH_URL`;
- the audience is `asset-management-api`;
- the token hasn't expired.

The user id is the `sub` claim.

- For: a leaked API key alone can't impersonate anyone. Forging a token needs the
  private key, which only Better Auth has. It stores the key in `auth.jwks`,
  encrypted with `BETTER_AUTH_SECRET` *(read)*. A stolen token expires within 15
  minutes. In the prototype, a tampered token and a token with the wrong audience
  were both rejected *(verified)*.
- Against: one new Python library, a JWKS fetch, and about 2 hours more than
  option A. FastAPI must be able to reach the Next server's JWKS URL. It caches
  the keys and only refetches when it sees an unknown key id, so this costs one
  request per restart.

Settings:

- **Payload:** by default the token contains the user's email, name and more.
  Set `jwt: { definePayload: () => ({}), audience: "asset-management-api" }` so it carries
  only `sub`, `iss`, `aud`, `iat` and `exp` *(verified)*. Personal details then
  never reach the API at all.
- **Library: PyJWT with the `crypto` extra** (`pyjwt[crypto]`, 2.x). It supports
  EdDSA and has `PyJWKClient` for fetching and caching a JWKS. Always pass
  `algorithms=["EdDSA"]` explicitly, so a token can't choose `none` or HS256.
  `PyJWKClient` is synchronous (urllib), so call it through `asyncio.to_thread`.

**Pick: option B.** The point of RLS is that a single mistake or leak doesn't
expose everyone's results. With option A, one leaked key would.

The API key stays. It still proves the call came from our Next server and keeps
the existing 401/403 checks in `api/security.py` unchanged. The token adds who
the call is for.

I also looked at a third way: FastAPI reads `auth.session` directly. I ruled it
out because it would tie the API to Better Auth's table layout and give the API a
login into the `auth` schema.

## 4. Row-level security

### Migration `0006_assessment_owner` (run as the owner `asset_management`)

The events crew (CAP-23) owns `0005_events`, which adds an insert-only `events`
table. This migration comes after it (`down_revision = "0005"`).

**Does `events` need RLS? No**, as long as it stays as described: codes only, no
personal data, read only by the admin /stats page. Turning RLS on would mean
picking an owner for each event. It would also mean writing a policy just so
/stats can read counts, which adds a moving part and protects nothing. Three
conditions keep that true:

- `events` must not carry `user_id`, email or any typed text. If it ever needs a
  link to a customer, it gets RLS like `assessments` at that point.
- It also shouldn't carry `assessment_id`, or a deleted customer's events could
  be tied back to their (readable) portfolio. Plain codes and timestamps are
  enough for stats.
- `create_app_role.sql` sets default privileges, so `asset_management_app` automatically
  gets SELECT and INSERT on `events`. That's fine for codes, but /stats must have
  its own admin check, because any signed-in request reaches the same database
  login.


```sql
-- Owner of each assessment: Better Auth's user id. Part of the immutable record.
ALTER TABLE assessments ADD COLUMN user_id text;

-- Old anonymous rows keep NULL (the table is immutable, so they can't be
-- backfilled). NOT VALID binds every new row only, like 0002 and 0003.
ALTER TABLE assessments ADD CONSTRAINT assessments_owned
  CHECK (user_id IS NOT NULL AND user_id <> '') NOT VALID;

CREATE INDEX ix_assessments_user_id ON assessments (user_id, created_at);

ALTER TABLE assessments ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_rows_read ON assessments FOR SELECT TO asset_management_app
  USING (user_id = current_setting('app.user_id', true));
CREATE POLICY own_rows_insert ON assessments FOR INSERT TO asset_management_app
  WITH CHECK (user_id = current_setting('app.user_id', true));

ALTER TABLE assessment_summaries ENABLE ROW LEVEL SECURITY;
-- The subquery itself runs under assessments' policy, so it only finds the
-- caller's own assessments.
CREATE POLICY own_summaries_read ON assessment_summaries FOR SELECT TO asset_management_app
  USING (EXISTS (SELECT 1 FROM assessments a WHERE a.id = assessment_id));
CREATE POLICY own_summaries_insert ON assessment_summaries FOR INSERT TO asset_management_app
  WITH CHECK (EXISTS (SELECT 1 FROM assessments a WHERE a.id = assessment_id));
```

Adding the column doesn't fire the immutability triggers, because those trigger on
row UPDATE, DELETE and TRUNCATE. The migration ran cleanly on a table that already
had rows *(verified)*.

Notes:

- **No UPDATE or DELETE policies.** `asset_management_app` has no such grants and the
  triggers forbid them anyway. With RLS on and no policy for a command, that
  command sees no rows, which is a third lock on the same door.
- **`user_id` is `text`, compared as text.** Once a connection has set
  `app.user_id`, an unset value reads as `''`, not NULL, so
  `current_setting(...)::uuid` would raise "invalid input syntax for type uuid"
  *(verified)*. Comparing text to text never errors. `''` simply matches nothing.
- **No foreign key to `auth."user"`.** A foreign key would give the API's tables
  a dependency on Better Auth's schema. It would also block deleting a user for
  good, since their assessments can never be deleted (see the account-deletion
  decision in section 8). The id comes from a verified token, so it's already
  trustworthy.
- **Existing anonymous rows:** `NULL = 'anything'` is never true, so after the
  migration the API can't see old rows. Their links return 404 *(verified)*. The
  rows stay in the database, readable by the owner for audit. They can't be
  "claimed" later, because that would mean updating an immutable row. See
  section 8.

### `assessment_summaries`: a join policy, not its own `user_id`

**Recommendation: the join policy above.** The summary's owner is always its
assessment's owner, so a second copy could only drift. The policy also covers a
gap the foreign key leaves open. Postgres checks foreign keys with RLS bypassed,
so without the INSERT policy user B could store a summary for user A's
assessment id. With the policy, that insert is refused with "new row violates
row-level security policy" *(verified)*. The extra lookup is one primary-key
probe, which is negligible.

### Telling Postgres who the user is, per request

**Where it hooks in.** `api/db.py:get_session` creates one `AsyncSession` per
request, and the routes in `api/router.py` commit on it. Postgres's
`set_config(..., true)` only lasts until the end of the current transaction. A
single statement at the start of the request is therefore **not enough**:

- `create_assessment` (`api/router.py:67`) commits once.
- `get_summary` (`api/router.py:187–192`) can commit, hit an `IntegrityError`,
  roll back, and then call `session.get` again in a **new** transaction. That
  last lookup would run with no user set and quietly show nothing.

So we set the user at the start of **every** transaction with SQLAlchemy's
`after_begin` session event:

```python
# api/db.py (sketch)
async def get_session(user_id: str = Depends(auth.current_user)) -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        @event.listens_for(session.sync_session, "after_begin")
        def _scope_to_user(_session, _transaction, connection):
            # true = local to this transaction: dropped at COMMIT/ROLLBACK, so a
            # pooled connection never carries one user's id into another request.
            connection.exec_driver_sql("SELECT set_config('app.user_id', $1, true)", (user_id,))
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
```

- `auth.current_user` is a new FastAPI dependency in `api/auth.py`. It reads
  `Authorization: Bearer`, verifies the token and returns `sub`. If the token is
  missing or invalid, it answers 401 before any database work.
- The user id travels as a bound parameter (`$1`), never pasted into the SQL text.
- In `create_assessment`, the INSERT adds `user_id=user_id`. A second dependency
  on `current_user` returns the cached value at no extra cost.
- In the prototype, with SQLAlchemy 2.1, asyncpg and a pool of one connection
  *(verified)*:
  - the user's own row was visible in the first transaction;
  - it was still visible after a commit, and again after a rollback, in the same
    session;
  - user B saw 0 rows for user A's id;
  - a plain session reusing the same pooled connection saw 0 rows, with the
    setting back to `''`.
- `is_local = true` matters. Setting the user for the whole connection would leak
  it into the next request that reuses that pooled connection.
- The unit tests override `get_session` with `FakeSession`, so they keep working.
  They will need a valid token or a `current_user` override.

### Why the owner role bypasses RLS, and why that's acceptable

Postgres applies RLS to everyone except:

- the table's owner (unless `FORCE ROW LEVEL SECURITY` is set);
- superusers;
- roles with `BYPASSRLS`.

Our owner `asset_management` saw all rows in the prototype *(verified)*. That's what we
want:

- Migrations run as the owner. They must see every row, for example to add or
  validate constraints, or to audit the old anonymous rows.
- The owner login is only in `MIGRATIONS_DATABASE_URL` and is never used by the
  running API.
- The owner still can't change history: UPDATE was refused by the immutability
  trigger *(verified)*.
- `asset_management_app` can't switch RLS off. `ALTER TABLE … DISABLE ROW LEVEL SECURITY`
  was refused with "must be owner", and `SET row_security = off` raised an error
  instead of showing rows *(verified)*.

**One real risk:** the README's quick-start says you may point `DATABASE_URL` at
the owner. That would silently switch RLS off for the API. The API should
**refuse to start** if its login owns `assessments`, is a superuser, or has
`BYPASSRLS`, and the README line should go. This check is about 15 lines in the
FastAPI lifespan.

### When no user is set

- `SELECT` returns 0 rows, so `session.get` returns `None`. `_load` then raises
  the existing `NOT_FOUND` (`api/router.py:120`), which is a 404 *(verified: 0
  rows)*.
- An `INSERT` is refused, by the `assessments_owned` check or the RLS policy
  *(verified)*.

In practice FastAPI answers 401 before it reaches the database. The database rule
is the backstop if our code ever has a bug.

## 5. What stays the same

- **Scoring and recommendation:** no change. `user_id` isn't an input to either,
  so re-running a stored assessment still reproduces its result.
- **Immutability:** triggers, `NOT VALID` checks and SELECT/INSERT-only grants all
  stay. `user_id` is written in the same single INSERT and never changes.
- **The AI summary never sees user details.** `summary.facts()`
  (`api/summary.py:95`) builds its facts from `AssessmentResult`, which has no
  user fields, and that stays so: `user_id` isn't added to `AssessmentResult`
  or the API responses. The JWT carries only `sub`, so the API never receives a
  name or email in the first place. A test pins the facts' keys.
- **No customer-typed text reaches the model.** That's why prompt injection isn't
  a risk today, and it must stay that way. Sign-up adds a new piece of typed text,
  the display name, and it must **never** go into `facts()`, the prompt or the
  logs. The free-text notes stay excluded as today.

## 6. Test plan

**Database tests** (`api/tests/test_db.py`, real Postgres, logged in as
`asset_management_app`, skipped when no database is available, as today):

1. User A can't read user B's assessment, even with the right id. The API
   returns 404 and a direct `SELECT` returns 0 rows.
2. With no user set, `SELECT count(*) FROM assessments` is 0.
3. An INSERT whose `user_id` doesn't match `app.user_id` is refused with
   SQLSTATE 42501. An INSERT with no `user_id` is refused too.
4. User B can't insert a summary for user A's assessment, and can't read A's
   summary.
5. Old anonymous rows are invisible to every user.
6. The user doesn't leak between requests: after a request for user A, a session
   on the same pooled connection sees 0 rows.
7. Same session, second transaction after a commit or rollback, as in the
   `get_summary` path: still scoped to the same user.
8. The API refuses to start when `DATABASE_URL` is the owner login.
9. The existing tests that insert as the app role (`INSERT_SCORED`) set
   `app.user_id` and include `user_id`.

**Token tests** (`api/tests/test_auth.py`, no database). Sign test tokens with a
locally generated Ed25519 key and serve a fake JWKS. Each of these gets a 401:

- a missing token;
- an expired token;
- the wrong issuer or audience;
- a bad signature;
- `alg: none` or HS256 signed with the public key;
- an unknown key id;
- a valid token but no API key (still 401, from the existing guard).

A valid token gets through.

**Unit:** `summary.facts()` keys stay exactly the current set (no user fields).

**Web e2e** (Playwright, full stack with `E2E_FULL_STACK=1`):

- sign up, fill in, submit, and land on your own result;
- a second user in a fresh browser context opens the first user's result URL and
  gets the not-found page;
- a signed-out visitor opening a result URL is sent to sign-in and comes back to
  the result afterwards;
- a draft filled in while signed out survives signing in and can be submitted.

The existing mocked e2e tests need a signed-in state. They can sign up once
against the auth database and reuse it with Playwright `storageState`.

## 7. Implementation steps (issue-sized, in order)

Steps 3 and 5 change both ends of the same call, so they ship together. Once the
API requires a token, the web must already send one.

1. **Auth database login and schema** (1 h)
   - Add `api/scripts/create_auth_role.sql`: the `asset_management_auth` login, schema
     `auth` owned by it, nothing granted to others.
   - Document it in the README.
2. **Better Auth in Next** (4–5 h)
   - Pin `better-auth@1.7.29` and add `pg`.
   - `web/src/lib/auth.ts`: Pool with `search_path=auth`, email + password, and
     `jwt({ jwt: { definePayload: () => ({}), audience: "asset-management-api" } })`, then
     `nextCookies()`.
   - The `api/auth/[...all]` route.
   - `/sign-in` and `/sign-up` pages, and sign in/out in the site header.
   - Run Better Auth's migrate step.
3. **Gate the pages and forward the token** (2 h)
   - `web/src/app/api/assessments/route.ts`: no session → 401. Otherwise get a
     token and send `Authorization: Bearer`.
   - `web/src/lib/results/api.ts`: same for both reads.
   - Results page: no session → redirect to sign-in.
   - Review step: "Sign in to see your result" when signed out.
4. **FastAPI token check** (2 h)
   - Add `pyjwt[crypto]`.
   - `api/auth.py` with `current_user` (JWKS via `PyJWKClient`, explicit
     `EdDSA`, issuer and audience).
   - Config: `AUTH_JWKS_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE`.
   - Token tests.
5. **Migration 0006, RLS and the session hook** (3 h)
   - The migration in section 4, the `after_begin` hook in `get_session`, and
     `user_id` on the INSERT.
   - The startup check refusing owner, superuser or `BYPASSRLS` logins.
   - Update `create_app_role.sql` comments and the README quick-start.
6. **Tests** (3 h): the database and e2e tests in section 6.
7. **Docs** (1 h)
   - `docs/architecture.md`: add sign-in and the token to the flow diagram, and
     the new roles to "Who can change what".
   - README: run steps and "What I cut".

## 8. Open decisions for you

Each has my recommendation first.

1. **How do customers sign in?**
   - **Recommended: email and password.** It needs no outside service and works
     in Docker as is.
   - Alternatives: magic link (needs an email-sending service) or Google (needs a
     Google developer setup). Both can be added later.
2. **How does the API know who's asking?**
   - **Recommended: the signed 15-minute token (option B).** A leaked API key
     alone then can't read anyone's results, at about 2 hours' extra work.
   - Alternative: a plain user-id header (option A).
3. **What happens to results saved before accounts?**
   - **Recommended: they stay stored but no one can open them in the app.** They
     can't be given an owner later, because records are never changed. Today's
     data is test data.
   - Alternative: keep old links public, which weakens the "only your own"
     promise.
4. **When must the customer sign in?**
   - **Recommended: at submit.** They can explore the whole questionnaire first,
     and their answers are kept while they sign in.
   - Alternative: before starting the questionnaire.
5. **Forgotten passwords?**
   - **Recommended: no reset for now.** A reset sends an email, which needs an
     email service. The sign-in page says so plainly. Add it together with an
     email service later.
6. **Deleting an account?**
   - **Recommended: offer "Delete my account", using crypto-shredding** (CAP-27,
     section 10).
     - Each customer's personal answers are locked with their own key.
     - Deleting the account throws the key away. Their records stay in place,
       unchanged, but can no longer be read by anyone.
     - The anonymous parts (profile, scores, funds) stay for audit and
       statistics.
     - It costs about 11 hours, and should ship in the same release as
       accounts.
   - Alternative: no deletion. That's simpler, but customers can't exercise
     their legal right to have their data deleted.
   - Section 10.9 has the smaller follow-up decisions.

## 9. Docker (CAP-21)

New environment variables (never commit real values):

| Where | Variable | What it is |
|---|---|---|
| web | `BETTER_AUTH_SECRET` | Random, at least 32 characters (`openssl rand -base64 32`). Signs cookies and encrypts the JWT private keys in `auth.jwks`, so changing it later needs Better Auth's versioned `BETTER_AUTH_SECRETS` rotation. Otherwise existing keys and sessions stop working *(read)*. |
| web | `BETTER_AUTH_URL` | The public address of the web app, e.g. `http://localhost:3000`. Used for redirects and as the token issuer. |
| web | `AUTH_DATABASE_URL` | `postgres://asset_management_auth:…@db:5432/asset_management`. The `auth` login, not the API's. |
| api | `AUTH_JWKS_URL` | Where the API fetches public keys, via the internal hostname: `http://web:3000/api/auth/jwks`. |
| api | `AUTH_ISSUER` | Must equal `BETTER_AUTH_URL`. It's the public address, so it differs from the internal JWKS host, and that's fine. |
| api | `AUTH_AUDIENCE` | `asset-management-api`. |

Startup order:

1. db
2. one-shot setup:
   - `create_app_role.sql` and `create_auth_role.sql`;
   - `alembic upgrade head` (owner);
   - Better Auth migrate (as `asset_management_auth`).
3. api and web.

The API fetches the JWKS on first use rather than at startup, so it doesn't need
web to be up first. Unknown key ids trigger one refetch, which also covers the
first-ever key, created when the first token is signed. Also make sure the
compose file gives the API the `asset_management_app` login, never the owner login, or RLS
is off (section 4).

CAP-27 (section 10) adds one more variable, for the **api only**:
`DATA_MASTER_KEY`, 32 random bytes in base64 (`openssl rand -base64 32`). It
locks every customer's data key. **If it's lost, every customer's answers
become unreadable**, so keep it outside the database and its backups. Pass it
through an env file or a secret, never written into the compose file itself.
The web container doesn't need it.

## 10. Right to be forgotten: crypto-shredding (CAP-27)

Status: design only, like the rest of this doc. No code was run for this
section; everything here is from reading the repo *(read)*.

### The problem, in plain words

An assessment is a permanent record: once written, nobody can change or delete
it. Privacy law, though, lets a person ask us to delete their data. Both can be
true if we **lock** each customer's personal details with a key that belongs to
that customer alone. To "forget" someone we throw away the key. The record stays
in place, unchanged, but the personal parts become unreadable noise, for us and
for anyone who later gets a copy of the database. What stays readable is the
anonymous part, such as "a Balanced profile, capped by a short horizon, put into
these funds". That part is still useful for audit and statistics.

### Recommendation in 5 lines

1. **Locked:** everything the customer typed or chose. That covers their answers
   (including year of birth and amounts), the free-text notes, their exclusions,
   the money amounts in the portfolio and the per-answer scoring detail. It all
   goes into one encrypted field per row.
2. **Readable:** profile, scorer and portfolio versions, the capacity, tolerance
   and combined scores, band cut-offs, which limit fired, currency, and the funds
   with their weights.
3. **The lock is done in the API, not in Postgres.** We use AES-256-GCM from
   Python's `cryptography` library. Each customer gets their own random key,
   stored in a new `user_keys` table, and that key is itself locked by one master
   key read from an environment variable.
4. **Deleting an account** deletes that customer's `user_keys` row and their
   Better Auth login. Nothing in `assessments` or `assessment_summaries` is
   touched, so immutability holds.
5. **Ship it in the same release as accounts (CAP-22).** Then no row that
   identifies a customer is ever written in plain text.

**Effort: about 11 hours (9–13).** The breakdown is below.

### 10.1 What gets locked and what stays readable

Today each row holds three JSON records *(read)*:

- `inputs`: the whole questionnaire as submitted (`api/schemas.py:53`);
- `scoring`: `scoring.Result.to_record()`;
- `recommendation`: `recommendation.Recommendation.to_record()`.

Personal details turn up in all three, not just `inputs`:

| Field today | Holds | Decision | Why |
|---|---|---|---|
| `inputs` (all of it) | year of birth, both amounts, every answer, exclusions, **free-text notes** | **Locked** | The customer's own answers. Notes can contain anything at all (health, family). |
| `scoring.capacity_breakdown`, `scoring.tolerance_breakdown` | each answer again, and **age as a number** (`api/scoring.py:171`) | **Locked** | Age is personal. With the breakdown readable, the answers could be read straight back. |
| `scoring.version`, `profile`, `score_profile`, `capacity`, `tolerance`, `combined`, `cutoffs`, `limits`, `binding_limit` | scores, and limit codes with fixed wording such as "Money is needed within 2 years." (`api/scoring.py:213`) | **Readable** | Needed for audit and stats, and for the database checks. They hold no typed values. `scoring.explain()` (`api/scoring.py:317`) only uses these fields, so the explanation still works after erasure. |
| `recommendation.inputs.initial_amount`, `.monthly_contribution` (`api/recommendation.py:300`) | amounts | **Locked** | Amounts are personal. |
| `recommendation.lines[].initial_amount`, `.monthly_amount` | amounts per fund | **Locked** | The fund amounts add up to the amount invested. |
| `recommendation.inputs.exclusions`, `recommendation.crypto_moved_by` | exclusion codes, including `sharia_only` | **Locked** | A Sharia preference reveals religion, which the law treats as extra-sensitive. |
| `recommendation.version`, `scoring_version`, `profile`, `targets`, `targets_variant`, `fx_note`, `universe`, `inputs.base_currency`, `inputs.limits`, `lines[]` (sleeve, weight, ticker, fund details, notes) | the portfolio | **Readable** | This describes the portfolio, not the person. |

Two honest limits:

- **The fund list can still hint at a Sharia preference** (for example a sukuk
  fund). We accept that because after erasure nothing links the row to a person:
  the login is gone, and `user_id` is a random string with nothing left to point
  to. If that isn't acceptable, the fund list would have to be locked too, and
  portfolio statistics would be lost. That is decision 3 below.
- **Before erasure the data is only pseudonymous.** We can still link it to an
  account. That is normal and expected; it becomes anonymous when the key and the
  login are gone.

**How it's stored:** migration `0007_personal_data` (after `0006_assessment_owner`) adds three columns to `assessments`:

- `personal bytea`: the locked part;
- `personal_key_version int`: which master key locked the user key, for rotation;
- `sealed_sha256 bytea`: see 10.3.

`inputs`, `scoring` and `recommendation` hold the readable parts only. The API
gets two functions:

- `split_personal(record) -> (readable, personal)`;
- `merge(readable, personal)`.

`merge(split(x)) == x` exactly, so "the stored record equals a fresh
`to_record()`" still holds while the key exists.

### 10.2 Where the keys live: in the API, not Postgres

| | **App-side (recommended)**: Python `cryptography`, AES-256-GCM | Postgres `pgcrypto` |
|---|---|---|
| Who sees the plain data and keys | Only the API process | Postgres too. The key travels inside SQL, where it can show up in `pg_stat_activity`, slow-query logs and `log_statement` output |
| A stolen database dump | Useless without the master key, which isn't in the database | Same, if the key never reaches a log, which is hard to guarantee |
| Tamper protection | GCM rejects any changed byte. We also bind each ciphertext to its row id and user id, so it can't be copied onto another row | `pgp_sym_encrypt` has no row binding unless we build one |
| Querying locked fields in SQL | Not possible, and we never need it | Possible, but it brings the key into SQL |
| New dependency | `cryptography` (already a dependency of `pyjwt[crypto]` from section 3) | An extension in the database |

How it works ("envelope" encryption):

- **Master key:** `DATA_MASTER_KEY`, 32 bytes, held only by the API.
- **Per-user data key:** 32 random bytes, created on the customer's first submit.
  It is stored in `user_keys` **locked with the master key** (AES-GCM, bound to
  the `user_id`).
- **Each assessment's personal part:** locked with the user's data key, using a
  fresh 12-byte random nonce. It is bound to `assessment id + user_id +
  "personal/v1"`, so a locked blob only opens on its own row.

The new table, created as the owner:

```sql
CREATE TABLE user_keys (
  user_id      text PRIMARY KEY,
  wrapped_key  bytea NOT NULL,
  key_version  int   NOT NULL,      -- which master key wrapped it (rotation)
  created_at   timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE user_keys ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, DELETE ON user_keys TO asset_management_app;   -- the only DELETE the API has anywhere
CREATE POLICY own_key ON user_keys TO asset_management_app
  USING (user_id = current_setting('app.user_id', true))
  WITH CHECK (user_id = current_setting('app.user_id', true));
```

- If two submits create a key at the same moment, one INSERT fails on the
  primary key, and that request reads the other's key.
- Changing the master key is an owner-run script that relocks every
  `user_keys.wrapped_key`. The owner bypasses RLS and can UPDATE this table;
  there's no immutability trigger on it. Data keys and assessments are never
  touched.
- `create_app_role.sql` currently grants SELECT and INSERT on every table by
  default, so the migration must grant `DELETE` on this one table explicitly.

### 10.3 "Re-run the scorer and get the same profile" after erasure

**While the key exists:** unchanged. The API decrypts, merges, and the existing
reproducibility tests re-run the scorer on the stored inputs.

**After erasure:** for that customer, it can't work any more, and that's the
point: the inputs are gone. What we can still prove:

1. **Which rules produced the result.** The readable `scoring_version`,
   capacity, tolerance and combined scores, cut-offs and limit codes still
   explain the profile in words (`scoring.explain()` needs nothing locked). The
   database checks still tie profile, scoring record and portfolio together.
2. **That the row is exactly what was written.** The triggers already block
   changes. As extra evidence the API stores `sealed_sha256`: a SHA-256 of the
   readable records plus the locked bytes, computed at insert. Anyone can
   recompute it later and see that nothing changed, even someone restoring a
   backup with the triggers switched off.

**What we deliberately don't store: a plain hash of the answers.** The answer
space is small: about 80 birth years times a few options per question, plus
round amounts. Someone could hash every likely combination until one matched,
and recover the "forgotten" answers that way. A hash of the inputs would undo
the erasure.

### 10.4 The AI summary's stored `facts`

**Confirmed: no personal data** *(read: `api/summary.py:95`)*.

`facts()` holds:

- the profile label;
- the average fee;
- the asset mix;
- each fund's ticker, name, weight, fee and market figures;
- the currency;
- the fixed-wording reason for the binding limit;
- fixed "situations" sentences.

No year of birth, age, amounts, notes or exclusion codes. The crypto sentence
says only "because of the customer's exclusions", not which one.

So `assessment_summaries` stays as it is and stays readable after erasure. Two
guards keep it that way:

- a test pins the set of `facts` keys and checks that no amount or age from the
  answers appears anywhere in the facts;
- `facts()` keeps reading from the merged result, and must never add a locked
  field.

### 10.5 How it fits with RLS and the database checks

- **RLS and encryption do different jobs.** RLS stops user B from reading A's
  rows. Encryption makes A's details unreadable once A is forgotten, and also to
  anyone holding only a database copy, including the owner login, because the
  master key isn't in the database. Both stay.
- **The existing `NOT VALID` checks keep working.** `assessments_scored`
  (migration 0002) compares `scoring->>'profile'` and `scoring->>'version'`.
  `assessments_with_recommendation` (0003) compares `recommendation->>'version'`
  and `->>'profile'`. All of these fields stay readable.
- **One new `NOT VALID` check, `assessments_personal_locked`:** every new row
  must have `personal IS NOT NULL` and `inputs = '{}'::jsonb`. The database then
  refuses any new row that has answers in plain text, even if a code bug tries to
  write them.
- **Old rows:**
  - rows from before accounts have plain inputs and no owner, so there's no one
    to identify and no key to delete;
  - rows written between CAP-22 and CAP-27 would be readable and linked to an
    account, which is why the recommendation ships both together.
- **Reading an erased result:** the key is gone, so the API answers 404, the same
  as for any other result you can't see. In practice the customer can't sign in
  any more anyway. A token issued just before deletion lives at most 15 minutes,
  and it finds no key either.

### 10.6 The delete flow

1. The customer chooses "Delete my account" and re-enters their password. Better
   Auth supports a password-confirmed `authClient.deleteUser({ password })`;
   deletion is off until `user.deleteUser.enabled: true` *(read)*.
2. Better Auth's `beforeDelete` hook calls a new API route, `DELETE /me/data-key`,
   with the customer's token. The API runs `DELETE FROM user_keys` (RLS limits it
   to their own row) and logs "data key erased" with no ids. If this step fails,
   the hook throws, so the login isn't deleted and the customer can retry.
3. Better Auth deletes the user. Its docs call this a "hard delete" of the user
   data. Whether that cascades to `session` and `account` rows isn't stated, so
   the implementation must check it *(not confirmed)*.

**Backups:** a backup taken before the deletion still holds the locked key, and
the master key still opens it. Erasure is therefore complete only when the
backups older than the deletion have expired. The privacy notice should say so,
for example "within 30 days". Don't log user ids, so no log ties a person to
their rows.

### 10.7 Tests

**Unit** (no database):

- `merge(split_personal(x)) == x` for v1 and v2 records;
- the readable part contains none of the answer values (year, amounts, notes
  text, exclusion codes);
- decrypting with the wrong row id, wrong user id, wrong data key, or one flipped
  byte fails;
- a data key locked under master key v1 still opens after rotation to v2.

**Database** (real Postgres, as `asset_management_app`):

- a new row with plain `inputs` or with no `personal` is refused by the check;
- user B can't read or delete A's `user_keys` row (0 rows affected);
- after A's key is deleted:
  - GET of A's assessment returns 404;
  - the owner can still read profile, versions, scores, limits and funds;
  - both `NOT VALID` checks still hold;
  - `sealed_sha256` still matches;
  - the summary row is untouched;
- the existing reproducibility test (re-score the stored inputs and get the
  stored profile) passes through decrypt-and-merge.

**Unit:** the `facts` keys stay exactly the current set, with no amounts or age.

**e2e:** sign up, submit, delete the account (password), and then:

- the old result link shows not-found;
- signing in with the old password fails.

### 10.8 Steps and effort (about 11 h)

1. `api/crypto.py`: master key loading, user key create, lock and open, and
   personal-part lock and open with row binding. Plus unit tests. (2.5 h)
2. `split_personal` / `merge` and `sealed_sha256`, wired into
   `create_assessment` and `_load`. (2.5 h)
3. Migration `0007_personal_data`: `personal`, `personal_key_version`, `sealed_sha256`,
   `assessments_personal_locked`, and `user_keys` with RLS and grants. (1.5 h)
4. Delete flow: `DELETE /me/data-key`, Better Auth `deleteUser` and
   `beforeDelete`, and a "Delete my account" page. (2 h)
5. Database and e2e tests from 10.7. (2 h)
6. Docs: this section into `architecture.md`, the master-key note in the README
   and Docker env. (0.5 h)

Together with CAP-22: about 27 hours.

### 10.9 Decisions for you

1. **Where the lock happens?**
   - **Recommended: in the API**, with one master key in an environment
     variable. The database never sees plain answers or keys.
   - Alternative: inside Postgres (pgcrypto).
2. **Ship with accounts?**
   - **Recommended: yes, in the same release.** No identifiable answers are ever
     stored unlocked.
   - Alternative: later, but rows written in between can't be locked
     retroactively (they never change).
3. **The fund list hints at a Sharia preference. Lock it too?**
   - **Recommended: no.** After erasure nothing links it to a person, and
     portfolio statistics stay possible.
   - Alternative: lock the fund list as well and lose those statistics.
4. **How long until a deletion is complete?**
   - **Recommended: say "within 30 days"** and keep database backups no longer
     than that.
   - Alternative: a shorter period, which needs shorter backup retention.
