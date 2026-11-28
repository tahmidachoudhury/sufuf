# 0002: API backend

- Status: proposed
- Date: 2026-11-28

**TL;DR:** Build the occupancy API in Node.js 22 LTS with Express, keeping the counts in memory for the hackathon. SQLite is the upgrade path if counts need to survive a restart.

## Context

The vision engine POSTs entry and exit events, and websites or alerts read the live occupancy back. Load is a few events per second per masjid at most, so speed doesn't matter. The criteria are team familiarity, time to a working `GET` and `POST`, and ease of deployment on the host chosen in #6. The owner chose Node with Express and asked to keep it very simple.

## Options considered

Scored 1 (poor) to 3 (good) against the criteria in #4.

| Option | Team familiarity | Time to working GET and POST | Ease of deployment | Performance (barely matters) |
|---|---|---|---|---|
| Node.js with Express | 3 | 3 | 3 | 2 |
| Node.js with Fastify | 2 | 3 | 3 | 3 |
| Python with FastAPI | 2 | 3 | 2 | 2 |
| Rust with Axum | 1 | 1 | 2 | 3 |

Express is the best-known Node framework and needs little boilerplate. It's slower than Fastify, which doesn't matter at this load. Fastify has built-in schema validation, but the team knows it less and doesn't need the extras. FastAPI shares a language with the vision engine and generates OpenAPI docs, but the two talk over HTTP so shared code buys little, and Python hosting is slightly more fiddly. Axum is the slowest to write and the least familiar.

Storage:

- **In memory** (a plain object keyed by masjid). Zero setup, but counts are lost on restart.
- **SQLite.** One file, survives restarts, no server. Adds a native dependency and a schema.
- **Postgres.** Durable and multi-instance, but needs a database server we don't need yet.

## Decision

Node.js 22 LTS with Express, storing occupancy in memory. The team knows it best, it's the quickest route to a working `GET` and `POST`, and it's the owner's choice. In-memory storage is the simplest option for a single demo process.

## Consequences

- The API is one file with a couple of routes and no database.
- Any restart or redeploy resets the counts to zero. That's fine for a demo but not for a real masjid.
- Memory state works with one instance only, so we can't run more than one process behind a load balancer.
- After the hackathon, move to SQLite (for example `better-sqlite3`) so counts and event history survive restarts. This also allows the attendance and donation comparisons in the README. Postgres is worth it only if several masajid share one hosted service.
