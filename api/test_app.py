import logging
import sqlite3

import pytest
from fastapi.testclient import TestClient

from api.app import create_app

CAMERA = {"X-API-Key": "camera-secret"}
ADMIN = {"X-API-Key": "admin-secret"}


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "test.db")


@pytest.fixture
def client(db_path):
    c = TestClient(create_app(db_path, camera_key="camera-secret", admin_key="admin-secret"))
    r = c.put("/api/v1/masjids/east", json={"name": "East Masjid", "capacity": 10}, headers=ADMIN)
    assert r.status_code == 200
    return c


def events(*items):
    """(direction, timestamp) or (direction, timestamp, event_id)."""
    out = []
    for item in items:
        e = {"direction": item[0], "timestamp": item[1]}
        if len(item) > 2:
            e["event_id"] = item[2]
        out.append(e)
    return {"camera_id": "main-door", "events": out}


def count(client):
    return client.get("/api/v1/masjids/east/occupancy").json()["count"]


def post(client, *items):
    return client.post("/api/v1/masjids/east/events", headers=CAMERA, json=events(*items))


def test_posting_events_updates_occupancy(client):
    r = post(client, ("in", "2026-11-28T12:00:00.100Z"), ("in", "2026-11-28T12:00:00.200Z"), ("out", "2026-11-28T12:00:01Z"))
    assert r.status_code == 200
    assert r.json()["accepted"] == 3
    occ = client.get("/api/v1/masjids/east/occupancy").json()
    assert (occ["count"], occ["capacity"], occ["percent"], occ["status"]) == (1, 10, 10, "open")


def test_count_is_clamped_at_zero_and_warns(client, caplog):
    with caplog.at_level(logging.WARNING, logger="sufuf.api"):
        post(client, ("out", "2026-11-28T12:00:00Z"))
    assert count(client) == 0
    assert "exit with nobody inside" in caplog.text


def test_a_retried_event_is_not_counted_twice(client):
    post(client, ("in", "2026-11-28T12:00:00.500Z"))
    assert post(client, ("in", "2026-11-28T12:00:00.500Z")).json()["duplicates"] == 1
    # The same instant written differently is still the same event.
    post(client, ("in", "2026-11-28T13:00:00.500+01:00"))
    assert count(client) == 1


def test_without_event_id_same_camera_and_instant_is_a_duplicate_whatever_the_direction(client):
    post(client, ("in", "2026-11-28T12:00:00.500Z"))
    assert post(client, ("out", "2026-11-28T12:00:00.500Z")).json()["duplicates"] == 1
    assert count(client) == 1


def test_two_people_on_the_same_frame_both_count_with_event_ids(client):
    r = post(client, ("in", "2026-11-28T12:00:00.500Z", "track-7"), ("in", "2026-11-28T12:00:00.500Z", "track-8"))
    assert r.json()["accepted"] == 2
    assert count(client) == 2
    # A retry of the same crossing, same event_id, is still a duplicate.
    assert post(client, ("in", "2026-11-28T12:00:00.500Z", "track-7")).json()["duplicates"] == 1
    assert count(client) == 2


def test_two_crossings_less_than_a_millisecond_apart_both_count(client):
    post(client, ("in", "2026-11-28T12:00:00.120100Z"), ("in", "2026-11-28T12:00:00.120900Z"))
    assert count(client) == 2


def test_crossings_arriving_out_of_order_are_counted_in_time_order(client):
    # The exit reaches the API before the entry it follows.
    post(client, ("out", "2026-11-28T12:00:02Z"))
    post(client, ("in", "2026-11-28T12:00:01Z"))
    assert count(client) == 0


def test_an_entry_and_an_exit_at_the_same_instant_give_the_same_count_in_either_order(db_path, tmp_path):
    first = TestClient(create_app(db_path, camera_key="camera-secret", admin_key="admin-secret"))
    first.put("/api/v1/masjids/a", json={"name": "A", "capacity": 10}, headers=ADMIN)
    first.post("/api/v1/masjids/a/events", headers=CAMERA, json=events(("in", "2026-11-28T12:00:00Z", "e1")))
    first.post("/api/v1/masjids/a/events", headers=CAMERA, json=events(("out", "2026-11-28T12:00:00Z", "e2")))
    second = TestClient(create_app(str(tmp_path / "other.db"), camera_key="camera-secret", admin_key="admin-secret"))
    second.put("/api/v1/masjids/a", json={"name": "A", "capacity": 10}, headers=ADMIN)
    second.post("/api/v1/masjids/a/events", headers=CAMERA, json=events(("out", "2026-11-28T12:00:00Z", "e2")))
    second.post("/api/v1/masjids/a/events", headers=CAMERA, json=events(("in", "2026-11-28T12:00:00Z", "e1")))
    a = first.get("/api/v1/masjids/a/occupancy").json()["count"]
    b = second.get("/api/v1/masjids/a/occupancy").json()["count"]
    assert a == b == 0


def test_a_camera_clock_running_ahead_cannot_bring_back_an_entry_cleared_by_a_reset(client):
    # Received before the reset, but stamped in the future by a fast clock.
    post(client, ("in", "2999-01-01T00:00:00Z", "early"))
    client.post("/api/v1/masjids/east/reset", headers=ADMIN)
    post(client, ("in", "2999-01-01T00:00:01Z", "after"))
    assert count(client) == 1


def test_a_late_crossing_from_before_a_reset_is_kept_but_not_counted(client):
    client.post("/api/v1/masjids/east/reset", headers=ADMIN)
    r = post(client, ("in", "2000-01-01T00:00:00Z"))
    assert r.json()["accepted"] == 1
    assert r.json()["before_reset"] == 1
    assert count(client) == 0
    post(client, ("in", "2999-01-01T00:00:00Z"))
    assert count(client) == 1


def test_status_follows_the_displayed_percentage(db_path):
    c = TestClient(create_app(db_path, camera_key="camera-secret", admin_key="admin-secret"))
    c.put("/api/v1/masjids/big", json={"name": "Big", "capacity": 600}, headers=ADMIN)
    stamps = [f"2026-11-28T12:00:{i // 1000:02d}.{i % 1000:03d}Z" for i in range(419)]
    c.post("/api/v1/masjids/big/events", headers=CAMERA,
           json={"camera_id": "d", "events": [{"direction": "in", "timestamp": t} for t in stamps]})
    occ = c.get("/api/v1/masjids/big/occupancy").json()
    # 419 / 600 is 69.8%: shown as 70%, so it must read busy, not open.
    assert (occ["count"], occ["percent"], occ["status"]) == (419, 70, "busy")


def test_status_thresholds(client):
    stamps = [f"2026-11-28T12:00:{s:02d}Z" for s in range(9)]
    post(client, *[("in", t) for t in stamps[:7]])
    assert client.get("/api/v1/masjids/east/occupancy").json()["status"] == "busy"
    post(client, *[("in", t) for t in stamps[7:]])
    assert client.get("/api/v1/masjids/east/occupancy").json()["status"] == "full"


def test_keys_are_checked(client):
    batch = events(("in", "2026-11-28T12:00:00Z"))
    assert client.post("/api/v1/masjids/east/events", json=batch).status_code == 401
    assert client.post("/api/v1/masjids/east/events", headers={"X-API-Key": "wrong"}, json=batch).status_code == 401
    # The camera key cannot do admin work.
    assert client.post("/api/v1/masjids/east/reset", headers=CAMERA).status_code == 401
    assert client.put("/api/v1/masjids/x", headers=CAMERA, json={"name": "X", "capacity": 5}).status_code == 401


def test_with_no_keys_configured_nothing_can_write_and_it_says_so(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="sufuf.api"):
        c = TestClient(create_app(str(tmp_path / "t.db"), camera_key="", admin_key=""))
    assert "is not set" in caplog.text
    r = c.put("/api/v1/masjids/x", headers={"X-API-Key": "anything"}, json={"name": "X", "capacity": 5})
    assert r.status_code == 401


def test_unknown_masjid_is_404(client):
    assert client.get("/api/v1/masjids/nowhere/occupancy").json() == {"error": "masjid_not_found"}
    r = client.post("/api/v1/masjids/nowhere/events", headers=CAMERA, json=events(("in", "2026-11-28T12:00:00Z")))
    assert r.status_code == 404


def test_unknown_route_has_the_same_error_shape(client):
    r = client.get("/api/v1/nothing-here")
    assert r.status_code == 404
    assert r.json() == {"error": "not_found"}


def test_bad_payload_is_400(client):
    assert post(client, ("sideways", "2026-11-28T12:00:00Z")).status_code == 400
    assert client.put("/api/v1/masjids/y", headers=ADMIN, json={"name": "Y", "capacity": 0}).status_code == 400


def test_a_timestamp_without_a_time_zone_is_refused(client):
    r = post(client, ("in", "2026-06-01T14:00:00"))
    assert r.status_code == 400
    # A number is not a written-out time zone either: 20261128 would be a date in 1970.
    r = client.post("/api/v1/masjids/east/events", headers=CAMERA,
                    json={"camera_id": "door", "events": [{"direction": "in", "timestamp": 20261128}]})
    assert r.status_code == 400
    assert r.json()["error"] == "bad_request"
    assert count(client) == 0


def test_a_timestamp_beyond_the_utc_range_is_a_clean_400_and_nothing_is_kept(client):
    # 9999-12-31 23:59:59 at UTC-1 is in the year 10000 in UTC.
    r = post(client, ("in", "2026-11-28T12:00:00Z", "ok"), ("in", "9999-12-31T23:59:59-01:00", "far"))
    assert r.status_code == 400
    assert r.json()["error"] == "bad_request"
    assert post(client, ("in", "2026-11-28T12:00:00Z", "ok")).json()["accepted"] == 1


def test_an_unexpected_error_is_json_and_still_allows_cross_origin(db_path):
    app = create_app(db_path, camera_key="camera-secret", admin_key="admin-secret")

    @app.get("/boom")
    def boom():
        raise RuntimeError("boom")

    r = TestClient(app, raise_server_exceptions=False).get("/boom", headers={"Origin": "https://some-masjid.org"})
    assert r.status_code == 500
    assert r.headers.get("access-control-allow-origin") == "*"
    assert r.json() == {"error": "internal_error"}


def test_a_huge_capacity_is_a_clean_400(client):
    r = client.put("/api/v1/masjids/h", headers=ADMIN, json={"name": "H", "capacity": 9223372036854775808})
    assert r.status_code == 400


def test_a_browser_page_may_post_with_its_key(client):
    r = client.options(
        "/api/v1/masjids/east/events",
        headers={
            "Origin": "https://engine.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-api-key",
        },
    )
    assert r.status_code == 200
    assert "POST" in r.headers.get("access-control-allow-methods", "")
    assert "x-api-key" in r.headers.get("access-control-allow-headers", "").lower()


def test_an_impossible_number_is_a_clean_400(client):
    body = '{"name": "Z", "capacity": 5, "latitude": 1e999}'
    r = client.put("/api/v1/masjids/z", headers={**ADMIN, "Content-Type": "application/json"}, content=body)
    assert r.status_code == 400
    assert r.json()["error"] == "bad_request"


def test_reset_and_list(client):
    post(client, ("in", "2999-01-01T00:00:00Z"))
    assert client.post("/api/v1/masjids/east/reset", headers=ADMIN).json()["count"] == 0
    listing = client.get("/api/v1/masjids").json()["masjids"]
    assert [m["masjid_id"] for m in listing] == ["east"]


def test_public_reads_allow_cross_origin(client):
    r = client.get("/api/v1/masjids/east/occupancy", headers={"Origin": "https://some-masjid.org"})
    assert r.headers.get("access-control-allow-origin") == "*"


def test_a_database_from_another_version_is_refused(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("create table events (id integer primary key)")
    old.commit()
    old.close()
    with pytest.raises(RuntimeError, match="another version"):
        create_app(str(path), camera_key="c", admin_key="a")


def test_the_count_survives_a_restart(client, db_path):
    post(client, ("in", "2026-11-28T12:00:00Z"), ("in", "2026-11-28T12:00:01Z"))
    again = TestClient(create_app(db_path, camera_key="camera-secret", admin_key="admin-secret"))
    assert again.get("/api/v1/masjids/east/occupancy").json()["count"] == 2


def stats(client, start, end, bucket=None, masjid="east"):
    params = {"from": start, "to": end}
    if bucket:
        params["bucket"] = bucket
    return client.get(f"/api/v1/masjids/{masjid}/stats", params=params)


def rows(body):
    return [(b["start"], b["entries"], b["exits"], b["peak_occupancy"]) for b in body["buckets"]]


def test_stats_per_hour_list_every_hour_with_its_crossings_and_peak(client):
    post(client,
         ("in", "2026-11-28T10:05:00Z", "a"), ("in", "2026-11-28T10:10:00Z", "b"), ("in", "2026-11-28T10:20:00Z", "c"),
         ("out", "2026-11-28T10:40:00Z", "d"), ("out", "2026-11-28T10:50:00Z", "e"), ("out", "2026-11-28T10:55:00Z", "f"),
         # Nothing at 11:00. A crossing on the hour belongs to the hour it starts.
         ("in", "2026-11-28T12:00:00Z", "g"), ("in", "2026-11-28T12:30:00Z", "h"), ("out", "2026-11-28T12:45:00Z", "i"),
         ("out", "2026-11-28T13:59:59.999Z", "j"),
         # At `to`, so outside [from, to).
         ("in", "2026-11-28T14:00:00Z", "k"))
    body = stats(client, "2026-11-28T10:00:00Z", "2026-11-28T14:00:00Z").json()
    assert body["bucket"] == "hour"
    assert rows(body) == [
        ("2026-11-28T10:00:00.000000Z", 3, 3, 3),
        ("2026-11-28T11:00:00.000000Z", 0, 0, 0),
        ("2026-11-28T12:00:00.000000Z", 2, 1, 2),
        ("2026-11-28T13:00:00.000000Z", 0, 1, 1),
    ]
    assert body["totals"] == {"entries": 5, "exits": 5}
    # The hour it was reached, never the crossing's own time.
    assert body["peak"] == {"at": "2026-11-28T10:00:00.000000Z", "occupancy": 3}
    # Nobody inside at all: no peak.
    assert stats(client, "2026-11-28T11:00:00Z", "2026-11-28T12:00:00Z").json()["peak"] is None


def test_stats_per_day_are_whole_days_from_midnight_utc(client):
    post(client,
         ("in", "2026-11-27T12:00:00Z", "a"), ("in", "2026-11-27T12:05:00Z", "b"), ("out", "2026-11-27T20:00:00Z", "c"),
         ("in", "2026-11-28T09:00:00Z", "d"), ("out", "2026-11-28T10:00:00Z", "e"), ("out", "2026-11-28T10:01:00Z", "f"))
    r = stats(client, "2026-11-27T07:00:00+01:00", "2026-11-29T01:00:00+01:00", bucket="day")
    assert r.status_code == 200
    assert r.json() == {
        "masjid_id": "east",
        "from": "2026-11-27T00:00:00.000000Z",   # rounded down to the day
        "to": "2026-11-29T00:00:00.000000Z",
        "bucket": "day",
        "buckets": [
            {"start": "2026-11-27T00:00:00.000000Z", "entries": 2, "exits": 1, "peak_occupancy": 2},
            {"start": "2026-11-28T00:00:00.000000Z", "entries": 1, "exits": 2, "peak_occupancy": 2},
        ],
        "totals": {"entries": 3, "exits": 3},
        "peak": {"at": "2026-11-27T00:00:00.000000Z", "occupancy": 2},
    }


def test_stats_never_narrow_below_one_bucket(client):
    # Asking for one microsecond around a crossing must not tell whether it happened then.
    post(client, ("in", "2026-11-28T03:17:42.123456Z", "night"))
    narrow = stats(client, "2026-11-28T03:17:42.123456Z", "2026-11-28T03:17:42.123457Z").json()
    wide = stats(client, "2026-11-28T03:00:00Z", "2026-11-28T04:00:00Z").json()
    assert narrow == wide
    assert narrow["peak"] == {"at": "2026-11-28T03:00:00.000000Z", "occupancy": 1}
    assert "03:17" not in str(narrow)


def test_stats_with_to_beyond_the_utc_range_is_a_400(client):
    r = stats(client, "9999-12-31T20:00:00Z", "9999-12-31T23:59:59-01:00")
    assert r.status_code == 400
    r = stats(client, "9999-12-31T20:00:00Z", "9999-12-31T23:30:00Z")   # rounding up would pass 9999
    assert r.status_code == 400


def test_stats_drop_to_zero_at_a_reset(client, monkeypatch):
    monkeypatch.setattr("api.app.now_iso", lambda: "2026-11-28T12:30:00.000000Z")
    post(client, ("in", "2026-11-28T12:10:00Z", "a"), ("in", "2026-11-28T12:20:00Z", "b"))
    client.post("/api/v1/masjids/east/reset", headers=ADMIN)
    post(client, ("in", "2026-11-28T13:15:00Z", "c"))
    body = stats(client, "2026-11-28T12:00:00Z", "2026-11-28T15:00:00Z").json()
    assert rows(body) == [
        ("2026-11-28T12:00:00.000000Z", 2, 0, 2),
        ("2026-11-28T13:00:00.000000Z", 1, 0, 1),
        ("2026-11-28T14:00:00.000000Z", 0, 0, 1),
    ]
    # Starting after the reset gives the same hour.
    assert rows(stats(client, "2026-11-28T13:00:00Z", "2026-11-28T14:00:00Z").json()) == [
        ("2026-11-28T13:00:00.000000Z", 1, 0, 1),
    ]
    assert count(client) == 1


def test_stats_carry_in_who_was_inside_before_from(client):
    post(client, ("in", "2026-11-28T08:00:00Z", "a"), ("in", "2026-11-28T08:10:00Z", "b"),
         ("in", "2026-11-28T08:20:00Z", "c"), ("out", "2026-11-28T10:30:00Z", "d"))
    body = stats(client, "2026-11-28T10:00:00Z", "2026-11-28T12:00:00Z").json()
    assert rows(body) == [
        ("2026-11-28T10:00:00.000000Z", 0, 1, 3),
        ("2026-11-28T11:00:00.000000Z", 0, 0, 2),
    ]
    assert body["peak"] == {"at": "2026-11-28T10:00:00.000000Z", "occupancy": 3}


def test_stats_put_an_entry_before_an_exit_at_the_same_instant(client):
    # The exit arrives first; replayed in arrival order it would be ignored
    # and leave one person inside for good.
    post(client, ("out", "2026-11-28T12:30:00Z", "e2"))
    post(client, ("in", "2026-11-28T12:30:00Z", "e1"))
    body = stats(client, "2026-11-28T12:00:00Z", "2026-11-28T14:00:00Z").json()
    assert rows(body) == [
        ("2026-11-28T12:00:00.000000Z", 1, 1, 1),
        ("2026-11-28T13:00:00.000000Z", 0, 0, 0),
    ]
    assert count(client) == 0


def test_stats_refuse_a_bad_range(client):
    def refused(*args, **kwargs):
        r = stats(client, *args, **kwargs)
        return r.status_code == 400 and r.json()["error"] == "bad_request" and r.json()["detail"]

    assert refused("2026-11-28T10:00:00", "2026-11-28T11:00:00Z")
    assert refused("0001-01-01T00:30:00+01:00", "0001-01-01T01:30:00+01:00")
    assert refused("2026-11-28T11:00:00Z", "2026-11-28T11:00:00Z")
    assert refused("2026-11-28T12:00:00Z", "2026-11-28T11:00:00Z")
    assert refused("2026-11-28T10:00:00Z", "2026-11-28T11:00:00Z", bucket="week")
    assert refused("2026-10-01T00:00:00Z", "2026-11-01T00:00:00.000001Z")
    assert refused("2025-01-01T00:00:00Z", "2026-01-02T00:00:00.000001Z", bucket="day")
    # The longest ranges allowed.
    assert len(stats(client, "2026-10-01T00:00:00Z", "2026-11-01T00:00:00Z").json()["buckets"]) == 31 * 24
    assert len(stats(client, "2025-01-01T00:00:00Z", "2026-01-02T00:00:00Z", bucket="day").json()["buckets"]) == 366


def test_stats_of_an_unknown_masjid_is_404(client):
    r = stats(client, "2026-11-28T10:00:00Z", "2026-11-28T11:00:00Z", masjid="nowhere")
    assert r.status_code == 404
    assert r.json() == {"error": "masjid_not_found"}


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}
