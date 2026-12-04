# Architecture

How a risk-profile assessment flows through Asset Management. GitHub renders these
diagrams natively. Scoring is described in [scoring_v2.md](scoring_v2.md) (and
[scoring.md](scoring.md) for v1), the portfolio in [recommendation.md](recommendation.md).

## 1. End-to-end flow

```mermaid
flowchart TD
    subgraph FE["Browser: Next.js + React Hook Form + zod"]
        A["Part A: Capacity<br/>age, horizon, amounts, emergency fund,<br/>income, share of net worth, withdrawals"]
        B["Part B: Tolerance<br/>goal, reaction to 20% drop, max loss,<br/>portfolio A/B/C, experience"]
        C["Part C: Constraints<br/>base currency, exclusions, optional notes"]
        D["Review and confirm<br/>(double-click guard, one submit in flight)"]
        A --> B --> C --> D
    end

    D -->|"POST /api/assessments<br/>(same origin)"| NX

    subgraph NS["Next.js server"]
        NX["Route handler: check Origin, JSON,<br/>read body capped at 16 KB,<br/>add secret X-API-Key"]
        RP["Results page /assessments/:id<br/>server-rendered; fixed copy keyed<br/>by stored codes, plus an optional<br/>AI summary streamed in last"]
    end

    NX -->|"POST /assessments + X-API-Key"| G

    subgraph BE["Backend: FastAPI"]
        G["Header guard<br/>host, key, origin, content type,<br/>body read and size-checked (413)"]
        V["Strict Pydantic validation<br/>(422 logs field names only)"]
        S["scoring_v2<br/>capacity C, tolerance T<br/>S = min(C,T) + ¼·|C − T|<br/>bands + hard limits → profile"]
        RE["recommendation_v1<br/>profile → sleeve weights,<br/>one ETF per sleeve, exclusions"]
        REC["Write ONE immutable row<br/>answers + scoring + portfolio<br/>6 s deadline"]
        GET["GET /assessments/:id<br/>stored row + fund figures"]
        MD["Market data<br/>1y/3y return, volatility, drawdown<br/>4 s timeout, 15 min cache"]
        G --> V --> S --> RE --> REC
        GET --> MD
    end

    X["curl / scripts / other sites"] -.->|"401 no key / 403 origin"| G

    U[("universe.json<br/>232 ETFs")] --> RE
    YF{{"yfinance 1.7.0"}} -->|"live"| MD
    SN[("snapshot.json")] -->|"per-ticker fallback"| MD

    REC --> DB[("Postgres<br/>API login: SELECT + INSERT only<br/>triggers block UPDATE/DELETE/TRUNCATE")]
    RP -->|"GET + X-API-Key"| GET
    GET --> DB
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
    C->>UI: Confirm on review screen
    UI->>NX: POST /api/assessments
    NX->>NX: Origin, content type, 16 KB cap
    NX->>API: POST /assessments + X-API-Key
    API->>API: Header guard, strict validation
    API->>API: Score (scoring_v2), then recommend (recommendation_v1)
    API->>DB: INSERT one row (never updated)
    DB-->>API: assessment id
    API-->>NX: 201 + id, profile, reasons
    NX-->>UI: 201
    UI->>C: Navigate to /assessments/:id
    UI->>NX: GET page
    NX->>API: GET /assessments/:id + X-API-Key
    API->>DB: SELECT row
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
        API->>API: facts from the stored result (no free-text notes)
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
    R["assessments row<br/>(one INSERT, never changed)"]
    R --> I["Inputs<br/>answers as submitted, input_version,<br/>created_at"]
    R --> W["scoring (scoring_version)<br/>points per answer, C, T, S, band,<br/>every limit that fired, binding limit,<br/>profile"]
    R --> O["recommendation (recommendation_version)<br/>targets variant, one line per sleeve:<br/>ETF, weight, amounts, notes,<br/>crypto moved and why, inputs used"]
    R -.-> D["Not stored: market figures<br/>fetched on read, shown with<br/>source + date"]
```

Database checks (added `NOT VALID`, so they bind new rows only) require every
new row to carry a profile matching its scoring record and a portfolio matching
its profile. Re-running the same scorer version on the stored inputs gives the
stored profile; tests check this for both scoring and recommendation.

## 6. Who can change what

- The **API** logs in as `asset_management_app`: `SELECT` and `INSERT` on its tables,
  nothing else (`api/scripts/create_app_role.sql`; later tables get the same
  rights through default privileges).
- **Migrations** run as the table owner (`MIGRATIONS_DATABASE_URL`).
- Even the owner can't `UPDATE`, `DELETE` or `TRUNCATE` assessments, their
  AI summaries or events: triggers reject them.
- The browser never sees the API key; it only talks to the Next server, which
  adds it.
- The form and the API validate against the same shared cases
  (`contracts/assessment-validation.json`), so they accept exactly the same answers.

## 7. Events and the /stats page

An `events` table (migration 0005) records what happened, so `/stats` can show how
far people get and where things fail. It holds **codes only**: a type, an optional
assessment id and visit id, and a small `data` object (a profile, a limit code, a
part letter, an HTTP status, a summary reject category, a market data source).
Never answers, notes or anything about a person. The database enforces an allow-list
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
It needs the API key, like every route, and an `X-Stats-Token` header.

**Access (interim, until accounts exist; then an admin role).** One shared
`STATS_TOKEN`, set to the same value for the website and the API:

- unset: `/stats` is a 404. The Next proxy (`web/src/proxy.ts`) checks this before
  the page renders, because a page that has started streaming can't return a 404;
- the page asks for the token once, through a Server Action that compares it in
  constant time and keeps it in an `httpOnly`, `SameSite=Strict` cookie scoped to
  `/stats` for 8 hours (`Secure` over https). That is the simplest option that keeps
  the token out of URLs, history, logs and page scripts. A query-string token would
  leak into all of those, and Basic auth can't be signed out of;
- the Next server, not the cookie, sends the token to the API, which checks it again.
