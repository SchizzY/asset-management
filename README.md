# Asset Management: risk profiling and portfolio recommendation

[![CI](https://github.com/SchizzY/asset-management/actions/workflows/ci.yml/badge.svg)](https://github.com/SchizzY/asset-management/actions/workflows/ci.yml)

A customer answers a 15-question suitability questionnaire. The API scores their
risk profile, turns it into a target allocation with one ETF per sleeve, stores
everything in one immutable record, and the results page explains it in plain
words, with live fund figures (or snapshot figures when Yahoo is unavailable).

Next.js 16 web app (`web/`) in front of a FastAPI + Postgres API (`api/`). The
browser only talks to the Next server, which holds the API key. Accounts are
email + password (Better Auth); Postgres row-level security shows each customer
only their own results, and deleting an account makes their answers unreadable
for good.

## Quick start

With [Docker](https://docs.docker.com/get-started/get-docker/) (Compose v2.17 or
later), from the repo root:

```sh
cp .env.example .env      # fill in each value; the file says how to make it
docker compose up --build
```

Open http://localhost:3000 once the log shows `proxy-1` starting. The first start
builds the images and sets up the database, which takes a few minutes (3 to 12 on
a 2-CPU machine, mostly downloads); later starts take seconds. Your results are
kept in a Docker volume between restarts. `docker compose down -v` deletes them.
No OpenRouter key is needed: without one, the results page has no AI summary.

To open it from another computer on your network, set `PUBLIC_URL` in `.env` to
this machine's address, e.g. `PUBLIC_URL=http://192.168.1.20:3000`, then stop the
running stack (Ctrl+C) and start it again with `docker compose up -d`. Sign-in
only works from that exact address.

With `make` installed, `make up`, `make test` and `make help` are shortcuts for
these commands.

**Without Docker** (Python 3.12+, Poetry, Node 22.18+, pnpm, Postgres 14+), and
for admin access, `/stats`, settings, health checks, tests and CI, see
[docs/operations.md](docs/operations.md).

## What I cut, why, and what's next

- **AI explains, it never decides.** The profile and portfolio come from tested,
  versioned rules. An AI model (via OpenRouter) only writes the optional "In plain
  words" summary from facts the code already calculated. Every number and fund in
  it is checked against the result before it's shown, and it's stored once so it
  never changes. It doesn't read the free-text notes. Next: use it to flag notes a
  person should look at (for example "I need this money for surgery next year"),
  never to change the score.
- **Accounts, kept small.** Email and password only, with no password reset and no
  email verification, because both need an email service. The database itself
  shows each customer only their own results, and deleting an account throws away
  the key to their answers while the anonymous result stays for audit. Next:
  password reset and magic links with an email service, and sign-in with Google.
- **Fund-list gaps are disclosed, not solved.** There are no currency-hedged
  funds, so EUR and GBP customers carry US-dollar risk; the results page warns
  about it, prominently for cautious profiles. There's no Sharia-compliant cash or
  gold fund, so those parts stay as plain cash, and SPSK is the only sukuk fund, so
  a Sharia portfolio's whole bond share is in one fund. Next: add hedged share
  classes and more Sharia funds to the list, and only then change the allocations.

## Docs

- [architecture.md](docs/architecture.md): how a submission flows, what the
  immutable record holds, who can change what, security headers, rate limits,
  accounts, account deletion and the admin role.
- [scoring_v2.md](docs/scoring_v2.md): the live risk scorer, its calibration and
  hard limits. [scoring.md](docs/scoring.md) is v1, kept for old records.
- [recommendation.md](docs/recommendation.md): target weights, fund selection,
  exclusions, currency, what is stored, and what didn't fit in the fund list.
- [accounts-design.md](docs/accounts-design.md): the design behind accounts,
  row-level security and crypto-shredding, with the options considered.
- [operations.md](docs/operations.md): running without Docker, settings, health
  checks, rate limits, `/stats`, admins, tests and CI.
- [brief.md](docs/brief.md): the original assignment.
