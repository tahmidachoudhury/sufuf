"""Sufuf API: takes crossing events from door cameras and serves live occupancy.

Contract: docs/api.md. Decisions: docs/adr/0002-api-backend.md.
"""

import heapq
import logging
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, AwareDatetime, BaseModel, BeforeValidator, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("sufuf.api")

# Status thresholds, in percent of capacity as displayed (docs/api.md).
BUSY_FROM = 70
FULL_FROM = 90

# Bucket sizes for the stats, and the longest range each may cover.
STATS_STEP = {"hour": timedelta(hours=1), "day": timedelta(days=1)}
STATS_MAX_RANGE = {"hour": timedelta(days=31), "day": timedelta(days=366)}

# Bump when the tables change. An older file is refused rather than silently
# run with old rules.
SCHEMA_VERSION = 1

SCHEMA = """
create table if not exists masjids (
    id text primary key,
    name text not null,
    capacity integer not null check (capacity > 0),
    latitude real,
    longitude real,
    count integer not null default 0,
    reset_at text,
    updated_at text not null
);
create table if not exists events (
    id integer primary key,
    masjid_id text not null references masjids(id),
    camera_id text not null,
    event_id text,
    dedupe_key text not null,
    direction text not null check (direction in ('in', 'out')),
    timestamp text not null,
    received_at text not null,
    unique (masjid_id, camera_id, dedupe_key)
);
create index if not exists events_by_time on events (masjid_id, timestamp);
create table if not exists resets (
    id integer primary key,
    masjid_id text not null references masjids(id),
    at text not null
);
"""


def written_out(value):
    # A number would be read as Unix seconds in UTC (20261128 is in 1970), so only text
    # with its time zone written out is taken.
    if not isinstance(value, str):
        raise ValueError("timestamp must be ISO 8601 text with a time zone, for example 2026-11-28T12:30:05Z")
    return value


def in_utc(ts: datetime) -> datetime:
    # For example 9999-12-31T23:59:59-01:00 is in the year 10000 in UTC.
    try:
        return ts.astimezone(timezone.utc)
    except OverflowError:
        raise ValueError("timestamp is out of range in UTC")


# A time without an offset could be local time anywhere, so it is refused
# rather than guessed.
UtcDatetime = Annotated[AwareDatetime, BeforeValidator(written_out), AfterValidator(in_utc)]


class CrossingEvent(BaseModel):
    direction: Literal["in", "out"]
    timestamp: UtcDatetime
    # One id per crossing, chosen by the camera (a session id and a running
    # number, never anything about the person). Two people crossing on the
    # same frame share a timestamp, so without it the second would be taken
    # for a retry of the first.
    event_id: Optional[str] = Field(default=None, min_length=1, max_length=64)


class EventBatch(BaseModel):
    camera_id: str = Field(min_length=1, max_length=64)
    events: list[CrossingEvent] = Field(min_length=1, max_length=500)


class MasjidIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    capacity: int = Field(gt=0, le=100_000)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def normalise(ts: datetime) -> str:
    """One spelling per instant, to the microsecond, so instants compare as text."""
    return ts.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def percent_of(count: int, capacity: int) -> int:
    return round(count * 100 / capacity)


def status_of(percent: int) -> str:
    # From the displayed percentage, so the screen never shows "70%" next to "open".
    if percent >= FULL_FROM:
        return "full"
    if percent >= BUSY_FROM:
        return "busy"
    return "open"


def bad_query(name: str, msg: str) -> RequestValidationError:
    """A 400 in the same shape as the framework's own validation errors."""
    return RequestValidationError([{"loc": ("query", name), "msg": msg}])


def occupancy_of(row: sqlite3.Row) -> dict:
    percent = percent_of(row["count"], row["capacity"])
    return {
        "masjid_id": row["id"],
        "name": row["name"],
        "count": row["count"],
        "capacity": row["capacity"],
        "percent": percent,
        "status": status_of(percent),
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "updated_at": row["updated_at"],
    }


def create_app(db_path: Optional[str] = None, camera_key: Optional[str] = None, admin_key: Optional[str] = None) -> FastAPI:
    db_path = db_path or os.environ.get("SUFUF_DB", "sufuf.db")
    camera_key = camera_key if camera_key is not None else os.environ.get("SUFUF_CAMERA_KEY", "")
    admin_key = admin_key if admin_key is not None else os.environ.get("SUFUF_ADMIN_KEY", "")
    if not camera_key or not admin_key:
        log.warning(
            "SUFUF_CAMERA_KEY or SUFUF_ADMIN_KEY is not set: the routes that need it will refuse every request (401)"
        )

    db = sqlite3.connect(db_path, check_same_thread=False)
    db.row_factory = sqlite3.Row
    has_tables = db.execute("select count(*) from sqlite_master where type = 'table'").fetchone()[0] > 0
    version = db.execute("pragma user_version").fetchone()[0]
    if has_tables and version != SCHEMA_VERSION:
        raise RuntimeError(
            f"{db_path} was created by another version of Sufuf (schema {version}, expected {SCHEMA_VERSION}). "
            "Move it aside or delete it, then start again."
        )
    # Tables and version in one transaction: a crash in between cannot leave a
    # new file that looks like an old one.
    db.executescript(f"begin; {SCHEMA} pragma user_version = {SCHEMA_VERSION}; commit;")
    lock = threading.Lock()

    app = FastAPI(title="Sufuf API", version="1.0.0")

    # Not an exception handler: Starlette runs that one outside CORSMiddleware,
    # so a browser would see a CORS error instead of this body. Added before
    # CORSMiddleware, so CORSMiddleware wraps it (the last added is outermost).
    @app.middleware("http")
    async def unexpected(request: Request, call_next):
        try:
            return await call_next(request)
        except Exception:
            log.exception("unexpected error")
            return JSONResponse(status_code=500, content={"error": "internal_error"})

    # Any origin may call the API: a masjid's website reads the count, and the
    # engine may run in a browser page (#19). Writes still need a key, and keys
    # travel in a header, not a cookie, so another site cannot borrow them.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Content-Type", "X-API-Key"],
    )

    @app.exception_handler(RequestValidationError)
    async def bad_request(_: Request, exc: RequestValidationError):
        detail = [{"loc": [str(part) for part in e.get("loc", ())], "msg": e.get("msg", "")} for e in exc.errors()]
        return JSONResponse(status_code=400, content={"error": "bad_request", "detail": detail})

    # Starlette's exception covers ours and the framework's own (unknown route,
    # wrong method), so every error has the same shape.
    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        code = str(exc.detail).lower().replace(" ", "_")
        return JSONResponse(status_code=exc.status_code, content={"error": code})

    def require_key(*allowed: str):
        valid = [k for k in allowed if k]

        def check(x_api_key: Optional[str] = Header(default=None)):
            if not x_api_key or x_api_key not in valid:
                raise HTTPException(status_code=401, detail="unauthorised")
        return check

    camera_or_admin = require_key(camera_key, admin_key)
    admin_only = require_key(admin_key)

    def masjid_row(masjid_id: str) -> sqlite3.Row:
        row = db.execute("select * from masjids where id = ?", (masjid_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="masjid_not_found")
        return row

    def recount(masjid_id: str, reset_at: Optional[str], new_ids: set) -> int:
        """Replays the crossings since the last reset in time order, never below zero.

        Replaying, rather than keeping a running total, means crossings that
        arrive out of order or late still land in the right place. At the same
        instant, entries come before exits, so arrival order never changes the
        result. A crossing counts after a reset only if it both happened and
        reached the server after it: a camera whose clock runs ahead cannot
        bring back an entry the reset cleared.
        """
        rows = db.execute(
            """select id, direction from events
               where masjid_id = ? and timestamp >= ? and received_at >= ?
               order by timestamp, direction, id""",
            (masjid_id, reset_at or "", reset_at or ""),
        ).fetchall()
        count = 0
        for row in rows:
            if row["direction"] == "in":
                count += 1
            elif count == 0:
                if row["id"] in new_ids:
                    log.warning("exit with nobody inside: masjid=%s event=%s", masjid_id, row["id"])
            else:
                count -= 1
        return count

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/api/v1/masjids")
    def list_masjids():
        rows = db.execute("select * from masjids order by name").fetchall()
        return {"masjids": [occupancy_of(r) for r in rows]}

    @app.get("/api/v1/masjids/{masjid_id}/occupancy")
    def occupancy(masjid_id: str):
        return occupancy_of(masjid_row(masjid_id))

    @app.get("/api/v1/masjids/{masjid_id}/stats")
    def stats(
        masjid_id: str,
        # Query() inside Annotated, or FastAPI drops the UTC conversion.
        from_: Annotated[UtcDatetime, Query(alias="from")],
        to: UtcDatetime,
        bucket: Literal["hour", "day"] = "hour",
    ):
        """Entries, exits and peak occupancy per hour or per day.

        `from` is rounded down and `to` up to whole buckets aligned to UTC, so the history
        never tells anything finer than one bucket: a public route must not let anyone find
        the time of a single crossing by narrowing the range.
        """
        masjid_row(masjid_id)
        if from_ >= to:
            raise bad_query("to", "must be after from")
        step = STATS_STEP[bucket]

        def floor(t):
            t = t.replace(minute=0, second=0, microsecond=0)
            return t.replace(hour=0) if bucket == "day" else t

        start, end = floor(from_), floor(to)
        try:
            if end < to:
                end += step
        except OverflowError:
            raise bad_query("to", "is out of range")
        if end - start > STATS_MAX_RANGE[bucket]:
            raise bad_query("to", f"at most {STATS_MAX_RANGE[bucket].days} days after from with bucket={bucket}")

        starts, t = [], start
        while t < end:
            starts.append(normalise(t))
            t += step
        until = normalise(end)

        with lock:  # a batch being written is seen whole or not at all
            resets = [r["at"] for r in db.execute(
                "select at from resets where masjid_id = ? and at < ? order by at", (masjid_id, until))]
            # Nobody is inside right after a reset, so the replay can start at
            # the last one before `from` rather than at the very first crossing.
            since = max((at for at in resets if at <= starts[0]), default="")
            rows = db.execute(
                """select timestamp, direction from events
                   where masjid_id = ? and timestamp >= ? and timestamp < ?
                   order by timestamp, direction, id""",
                (masjid_id, since, until),
            ).fetchall()

        # The same replay as the live count, never below zero, back to 0 at
        # each reset. At the same instant: the reset, then the bucket's start,
        # then the crossings, entries before exits.
        buckets = [{"start": s, "entries": 0, "exits": 0, "peak_occupancy": 0} for s in starts]
        timeline = heapq.merge(
            ((at, 0, "") for at in resets),
            ((s, 1, i) for i, s in enumerate(starts)),
            ((r["timestamp"], 2, r["direction"]) for r in rows),
        )
        inside, current, peak = 0, None, None
        for at, kind, value in timeline:
            if kind == 0:
                inside = 0
            elif kind == 1:
                current = buckets[value]
            else:
                inside = inside + 1 if value == "in" else max(inside - 1, 0)
                if current is not None:
                    current["entries" if value == "in" else "exits"] += 1
            if current is not None:
                current["peak_occupancy"] = max(current["peak_occupancy"], inside)
                if inside > (peak["occupancy"] if peak else 0):
                    # The bucket, never the crossing's own time (see the docstring).
                    peak = {"at": current["start"], "occupancy": inside}

        return {
            "masjid_id": masjid_id,
            "from": starts[0],
            "to": until,
            "bucket": bucket,
            "buckets": buckets,
            "totals": {"entries": sum(b["entries"] for b in buckets), "exits": sum(b["exits"] for b in buckets)},
            "peak": peak,
        }

    @app.put("/api/v1/masjids/{masjid_id}", dependencies=[Depends(admin_only)])
    def upsert_masjid(masjid_id: str, body: MasjidIn):
        with lock, db:
            db.execute(
                """insert into masjids (id, name, capacity, latitude, longitude, count, updated_at)
                   values (?, ?, ?, ?, ?, 0, ?)
                   on conflict(id) do update set name = excluded.name, capacity = excluded.capacity,
                   latitude = excluded.latitude, longitude = excluded.longitude""",
                (masjid_id, body.name, body.capacity, body.latitude, body.longitude, now_iso()),
            )
            return occupancy_of(masjid_row(masjid_id))

    @app.post("/api/v1/masjids/{masjid_id}/events", dependencies=[Depends(camera_or_admin)])
    def post_events(masjid_id: str, batch: EventBatch):
        accepted = duplicates = before_reset = 0
        new_ids = set()
        with lock, db:
            # Taken under the lock, so no reset can fall between this time and the insert.
            received = now_iso()
            reset_at = masjid_row(masjid_id)["reset_at"]
            for event in batch.events:
                ts = normalise(event.timestamp)
                dedupe_key = f"id:{event.event_id}" if event.event_id else f"ts:{ts}"
                cur = db.execute(
                    """insert or ignore into events
                       (masjid_id, camera_id, event_id, dedupe_key, direction, timestamp, received_at)
                       values (?, ?, ?, ?, ?, ?, ?)""",
                    (masjid_id, batch.camera_id, event.event_id, dedupe_key, event.direction, ts, received),
                )
                if cur.rowcount == 0:
                    duplicates += 1
                    continue
                accepted += 1
                new_ids.add(cur.lastrowid)
                if reset_at and ts < reset_at:
                    before_reset += 1
            if accepted:
                count = recount(masjid_id, reset_at, new_ids)
                db.execute("update masjids set count = ?, updated_at = ? where id = ?", (count, received, masjid_id))
            return {
                "accepted": accepted,
                "duplicates": duplicates,
                "before_reset": before_reset,
                **occupancy_of(masjid_row(masjid_id)),
            }

    @app.post("/api/v1/masjids/{masjid_id}/reset", dependencies=[Depends(admin_only)])
    def reset(masjid_id: str):
        with lock, db:
            # Under the lock too: a batch recorded just before cannot carry a later receipt time.
            at = now_iso()
            masjid_row(masjid_id)
            db.execute("update masjids set count = 0, reset_at = ?, updated_at = ? where id = ?", (at, at, masjid_id))
            db.execute("insert into resets (masjid_id, at) values (?, ?)", (masjid_id, at))
            return occupancy_of(masjid_row(masjid_id))

    return app


app = create_app()
