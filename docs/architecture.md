# Architecture

How a risk-profile assessment flows through Asset Management. GitHub renders these
diagrams natively. Dashed boxes are planned but not built yet.

## 1. End-to-end flow

```mermaid
flowchart TD
    subgraph FE["Browser: Next.js + React Hook Form"]
        A["Part A: Capacity<br/>age, horizon, amounts, emergency fund,<br/>income, share of net worth, withdrawals"]
        B["Part B: Tolerance<br/>goal, reaction to 20% drop, max loss,<br/>portfolio A/B/C, experience"]
        C["Part C: Constraints<br/>base currency, exclusions, optional notes"]
        D["Review and confirm<br/>(double-click guard, one submit in flight)"]
        A --> B --> C --> D
    end

    D -->|"POST /api/assessments<br/>(same origin)"| NX

    subgraph NS["Next.js server: route handler"]
        NX["Check Origin, JSON, size<br/>add secret X-API-Key"]
    end

    NX -->|"POST /assessments + X-API-Key"| G

    subgraph BE["Backend: FastAPI"]
        G["Header guard<br/>host, key, origin, size, content type"]
        V["Strict Pydantic validation<br/>(422 logs field names only)"]
        REC["Write ONE immutable record<br/>6 s deadline"]
        S["Score capacity + tolerance<br/>S = min(C,T) + 0.25·abs(C − T)<br/>bands + hard caps → profile"]
        RE["Profile → allocation<br/>pick ETFs, apply exclusions"]
        MD["Market data<br/>returns, volatility, drawdown"]
        G --> V --> REC
        V -.-> S -.-> RE -.-> MD -.-> REC
    end

    X["curl / scripts / other sites"] -.->|"401 no key / 403 origin"| G

    U[("universe.json<br/>232 ETFs")] -.-> RE
    YF{{"yfinance"}} -.->|"works"| MD
    SN[("snapshot.json")] -.->|"fallback"| MD

    REC --> DB[("Postgres<br/>insert-only, trigger blocks UPDATE/DELETE")]
    DB -.->|"GET /assessments/:id"| R["Results page<br/>profile, reasons, allocation,<br/>instruments, disclaimer"]

    classDef planned stroke-dasharray: 5 5,color:#888
    class S,RE,MD,U,YF,SN,R planned
```

## 2. A submission over time

```mermaid
sequenceDiagram
    actor C as Customer
    participant UI as Browser (Next.js)
    participant NX as Next server
    participant API as FastAPI
    participant DB as Postgres

    C->>UI: Fill in 3 parts (draft saved in browser)
    C->>UI: Confirm on review screen
    UI->>NX: POST /api/assessments
    NX->>NX: Origin, content type, size checks
    NX->>API: POST /assessments + X-API-Key
    API->>API: Header guard, then strict validation
    Note over API: Planned: score → recommend → market data<br/>(yfinance, snapshot.json fallback)
    API->>DB: INSERT record (never updated)
    DB-->>API: assessment id
    API-->>NX: 201 + id
    NX-->>UI: 201 + id
    UI->>C: Confirmation (results page planned)
```

## 3. When the database is down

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
    Note over UI: Answers stay in the saved draft
    Note over API,DB: Next request after recovery → 201, no restart
```

## 4. What goes into the immutable record

```mermaid
flowchart LR
    R["Assessment record<br/>(one row, never changed)"]
    R --> I["Inputs<br/>raw answers, input_version, created_at"]
    R -.-> V["Versions<br/>scoring_version (weights, bands, caps),<br/>allocation table, universe"]
    R -.-> W["Why<br/>points per answer, C, T, S,<br/>band, caps fired"]
    R -.-> O["Outputs<br/>profile, allocation, ETFs, amounts"]
    R -.-> D["Market data used<br/>values + source: live or snapshot + timestamp"]

    classDef planned stroke-dasharray: 5 5,color:#888
    class V,W,O,D planned
```
