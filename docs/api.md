# API contract

Version 1. Base path `/api/v1`. All times are ISO 8601 in UTC. The running API also serves this contract as OpenAPI at `/docs` and `/openapi.json`.

## Plugging in the engine

1. An admin creates the masjid once, with its capacity (`PUT /api/v1/masjids/{masjid_id}`, admin key). Until then, posting events for it returns `404`.
2. The engine posts each crossing to `POST /api/v1/masjids/{masjid_id}/events` with the camera key, giving every crossing its own `event_id`: a session id drawn when the engine starts, then a running number. The id must say nothing about the person, so no track number goes in it (see docs/privacy.md), and the session id keeps a restart from reusing old ids, which would get real crossings rejected as duplicates.
3. If a request fails on the network or with a `5xx`, the engine sends the same batch again: duplicates are recognised and not counted twice. A `4xx` is not retried: fix the request instead.

```python
import httpx

import uuid
from datetime import datetime, timezone

API = "https://<tunnel-address>"
SESSION = uuid.uuid4().hex[:8]  # drawn once, when the engine starts
# The real time of the crossing, never a fixed date: after a reset, an older
# timestamp is kept but not counted.
now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
crossing = {"direction": "in", "timestamp": now, "event_id": f"{SESSION}-000001"}  # then -000002...
r = httpx.post(f"{API}/api/v1/masjids/east-london/events",
               headers={"X-API-Key": CAMERA_KEY},
               json={"camera_id": "main-door", "events": [crossing]})
r.raise_for_status()
```

## Keys

Write routes need a key in the `X-API-Key` header. There are two keys, both set as environment variables on the server:

- `SUFUF_CAMERA_KEY`: lets a camera post events.
- `SUFUF_ADMIN_KEY`: lets an admin create or update a masjid and reset its count. The admin key can also post events.

If a key is not set, the routes that need it refuse every request, and the server says so in its log when it starts. Read routes are public. Every route allows cross-origin requests, so a masjid's website can read the count and an engine running in a browser page can post; writes still need the key. A key placed in a browser page can be read by whoever opens that page, so only use the camera key that way for the demo.

For the hackathon there is one camera key for every masjid: a camera that has it can post for any masjid. One key per masjid is the step after the hackathon (see ADR 0002).

## Status

The status follows the percentage as displayed, rounded to a whole number, so "70%" never sits next to "open".

| Status | Displayed percentage |
| --- | --- |
| `open` | below 70 |
| `busy` | 70 to 89 |
| `full` | 90 and above |

## Endpoints

### `POST /api/v1/masjids/{masjid_id}/events`

Camera or admin key. Sends one or more crossings (up to 500 per request).

```json
{
  "camera_id": "main-door",
  "events": [
    { "direction": "in", "timestamp": "2026-11-28T12:30:05.120Z", "event_id": "3f9a1c2e-000041" },
    { "direction": "out", "timestamp": "2026-11-28T12:30:07.480Z", "event_id": "3f9a1c2e-000042" }
  ]
}
```

- **One event per crossing**, not a running total, so the events can be audited and replayed later.
- **`event_id`** (recommended): one id per crossing, unique for good for that camera: a session id drawn when the engine starts, then a running number, with no track number in it. A crossing already received with the same camera and `event_id` is a duplicate and is not counted again. Without `event_id`, the duplicate check uses the camera and the timestamp, so two people crossing on the same frame would count once: send an `event_id`.
- **Timestamps**: ISO 8601 text that includes a time zone, for example `Z`: one without (`2026-11-28T12:30:05`), or a number, is refused with `400`, as is one that falls outside years 1 to 9999 once converted to UTC. At least millisecond precision. Up to the microsecond is kept as sent; anything finer is cut to the microsecond.
- **Order does not matter.** The count is replayed from the crossings in time order, so crossings that arrive late or out of order still land in the right place. At the same instant, entries come before exits. It never goes below zero; an exit with nobody inside is logged and ignored.
- **After a reset**, a crossing counts only if it both happened and reached the server after the reset. Crossings from before it are kept for the record but not counted. The reset time is the server's clock, so the camera's clock should be set correctly (network time).

Response `200`:

```json
{ "accepted": 2, "duplicates": 0, "before_reset": 0, "masjid_id": "east-london", "name": "East London Masjid", "count": 412, "capacity": 600, "percent": 69, "status": "open", "latitude": 51.517, "longitude": -0.065, "updated_at": "2026-11-28T12:30:07.512000Z" }
```

### `GET /api/v1/masjids/{masjid_id}/occupancy`

Public.

```json
{ "masjid_id": "east-london", "name": "East London Masjid", "count": 412, "capacity": 600, "percent": 69, "status": "open", "latitude": 51.517, "longitude": -0.065, "updated_at": "2026-11-28T12:30:07.512000Z" }
```

### `GET /api/v1/masjids`

Public. Every masjid with its current occupancy, for the comparison view ("is the next masjid freer?").

```json
{ "masjids": [ { "masjid_id": "east-london", "name": "East London Masjid", "count": 412, "capacity": 600, "percent": 69, "status": "open", "latitude": 51.517, "longitude": -0.065, "updated_at": "2026-11-28T12:30:07.512000Z" } ] }
```

### `PUT /api/v1/masjids/{masjid_id}`

Admin key. Creates the masjid or updates its name, capacity (1 to 100,000) and location. The current count is kept.

```json
{ "name": "East London Masjid", "capacity": 600, "latitude": 51.517, "longitude": -0.065 }
```

### `POST /api/v1/masjids/{masjid_id}/reset`

Admin key. Sets the count back to zero, for example after a prayer or at the end of the day. Returns the occupancy.

### `GET /healthz`

Public. `{ "status": "ok" }`

## Errors

Every error has the shape `{ "error": "<code>" }`, plus `detail` for validation errors.

| Status and code | When |
| --- | --- |
| `400 bad_request` | The body is malformed: unknown direction, timestamp without a time zone, capacity of zero, missing field |
| `401 unauthorised` | Missing or wrong key on a write route |
| `404 masjid_not_found` | No masjid with that id |
| `404 not_found` | No such route |
| `405 method_not_allowed` | The route exists but not with that method |
| `500 internal_error` | An unexpected error on the server (it is logged there) |
