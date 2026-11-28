# 0002: API backend

- Status: proposed
- Date: 2026-11-28

## Context

The API takes a few crossing events per second per masjid at most and serves the live count to a status page. We have one weekend, and the vision engine is written in Python. The criteria from #4: team familiarity, time to a working GET and POST, ease of deploying on the host from #6. Load is tiny, so raw performance hardly matters.

## Options considered

| | Familiarity | Time to GET and POST | Deploy | Notes |
| --- | --- | --- | --- | --- |
| Python 3.11 with FastAPI | High: same language as the engine | Minutes, with validation and OpenAPI docs generated | One Dockerfile, runs anywhere | Can share event models with the engine |
| Node with Fastify or Express | Medium | Minutes | Easy on most platforms | A second language in the repo |
| Rust with Axum | Low | Hours | Single binary | Robust, but slower to write on a hackathon timeline |

For storage: in-memory loses the count on restart, Postgres needs a hosted database, and SQLite keeps the raw events in one file with no extra service.

## Decision

Python 3.11 with FastAPI, served by Uvicorn, with SQLite as storage. It is the language the engine already uses, it gives request validation and OpenAPI documentation for free, and SQLite keeps every raw event (needed by the footfall research in #23) without running a database server.

## Consequences

- The engine team can read and run the API without learning a new stack.
- SQLite is one file: the host must give it a persistent disk, or the count is lost on redeploy (see 0003).
- One process writes at a time, which is far more than enough here. If many masjids used one server after the hackathon, we would move to Postgres.
- There is one camera key for every masjid, so a camera can post for any masjid. That is fine for a demo with one door; a real pilot needs one key per masjid.
