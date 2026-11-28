"""Fills a running Sufuf API with a fictional past week, for the demo.

Creates four demo masjids and posts made-up crossings for the seven days
before today: the five daily prayers, Jumu'ah close to capacity on Friday at
13:00, a Thursday talk at 19:00, a Saturday class at 11:00 and a Sunday family
day at 11:00. It never resets or deletes anything. Standard library only.

    SUFUF_ADMIN_KEY=... SUFUF_CAMERA_KEY=... python scripts/seed_demo.py

SUFUF_API_URL defaults to http://127.0.0.1:8000. Every number comes from a
fixed seed, so running it again sends the same crossings with the same ids,
and the API counts none of them twice.
"""

import json
import os
import random
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from datetime import datetime, time, timedelta, timezone

# 127.0.0.1 rather than localhost: on Windows, Python tries IPv6 first and
# waits two seconds per request before falling back to where uvicorn listens.
API = os.environ.get("SUFUF_API_URL", "http://127.0.0.1:8000").rstrip("/")
ADMIN_KEY = os.environ.get("SUFUF_ADMIN_KEY", "")
CAMERA_KEY = os.environ.get("SUFUF_CAMERA_KEY", "")
SEED = 2026


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None   # never follow a redirect: the keys must not go to another address


OPENER = urllib.request.build_opener(_NoRedirect)
BATCH = 500  # the most the API takes in one request

# Made-up masjids, with no location so that none points at a real one. The names
# are the demo video's, chosen because no real UK masjid carries them.
MASJIDS = [
    ("al-mithal-demo", "Masjid Al-Mithal (demo)", 600),
    ("demo-north", "North Masjid (demo)", 500),
    ("demo-south", "South Masjid (demo)", 350),
    ("demo-west", "West Masjid (demo)", 400),
]

# (time, turnout at a masjid of 600, arrivals up to this many minutes before,
# minutes until people leave). Jama'ah times in London in late November:
# London is on GMT, which is UTC, from late October to late March.
FAJR = ("06:45", 25, 15, (8, 20))
DHUHR = ("12:30", 40, 15, (8, 20))
ASR = ("14:00", 30, 15, (8, 20))
MAGHRIB = ("16:00", 90, 15, (8, 25))
ISHA = ("19:30", 45, 15, (8, 25))
JUMUAH = ("13:00", 575, 45, (35, 60))  # khutbah then prayer, in place of Dhuhr
TALK = ("19:00", 110, 20, (80, 110))     # Thursday evening talk, staying for Isha
CLASS = ("11:00", 60, 15, (75, 100))     # Saturday morning class
FAMILY_DAY = ("11:00", 210, 30, (120, 200))  # Sunday family day
EXTRAS = {3: [TALK], 5: [CLASS], 6: [FAMILY_DAY]}  # by weekday, Monday = 0


def crossings(day, rng, scale):
    """(time, direction) of every crossing that day, each visitor in then out."""
    gatherings = [FAJR, JUMUAH if day.weekday() == 4 else DHUHR, ASR, MAGHRIB, ISHA]
    gatherings += EXTRAS.get(day.weekday(), [])
    out = []
    for start, turnout, early, (stay_min, stay_max) in gatherings:
        t = datetime.combine(day, time.fromisoformat(start), timezone.utc)
        # Jumu'ah stays close to capacity without passing it; the rest varies more.
        spread = (0.95, 1.03) if (start, turnout) == JUMUAH[:2] else (0.8, 1.2)
        for _ in range(round(turnout * scale * rng.uniform(*spread))):
            out.append((t - timedelta(minutes=rng.uniform(0, early)), "in"))
            out.append((t + timedelta(minutes=rng.uniform(stay_min, stay_max)), "out"))
    return sorted(out)


def call(method, path, key, body):
    request = urllib.request.Request(
        API + path,
        data=json.dumps(body).encode(),
        method=method,
        headers={"Content-Type": "application/json", "X-API-Key": key},
    )
    try:
        with OPENER.open(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} {path} failed: {e.code} {e.read().decode()}")
    except urllib.error.URLError as e:
        sys.exit(f"Cannot reach {API}: {e.reason}")


def main():
    if not ADMIN_KEY or not CAMERA_KEY:
        sys.exit("Set SUFUF_ADMIN_KEY and SUFUF_CAMERA_KEY, and SUFUF_API_URL if the API is not on 127.0.0.1:8000.")
    parts = urlsplit(API)
    if parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "localhost", "::1"):
        sys.exit(f"{API} is plain http to another machine: the admin key would travel unencrypted. "
                 "Use the tunnel's https address.")
    today = datetime.now(timezone.utc).date()
    days = [today - timedelta(days=k) for k in range(7, 0, -1)]
    for masjid_id, name, capacity in MASJIDS:
        call("PUT", f"/api/v1/masjids/{masjid_id}", ADMIN_KEY, {"name": name, "capacity": capacity})
        events = []
        for day in days:
            # One generator per masjid and day, so a day's crossings are the
            # same whenever the script runs. The session id is drawn from it
            # too, like the engine's, followed by a running number.
            rng = random.Random(f"{SEED}-{masjid_id}-{day}")
            session = f"{rng.getrandbits(32):08x}"
            for n, (t, direction) in enumerate(crossings(day, rng, capacity / 600)):
                stamp = t.isoformat(timespec="milliseconds").replace("+00:00", "Z")
                events.append({"direction": direction, "timestamp": stamp, "event_id": f"{session}-{n}"})
        added = repeated = 0
        for i in range(0, len(events), BATCH):
            r = call("POST", f"/api/v1/masjids/{masjid_id}/events", CAMERA_KEY,
                     {"camera_id": "demo-door", "events": events[i:i + BATCH]})
            added += r["accepted"]
            repeated += r["duplicates"]
        print(f"{name}: {added} crossings added, {repeated} already there")
    print(f"\nFor example: {API}/api/v1/masjids/al-mithal-demo/stats?from={days[0]}T00:00:00Z&to={today}T00:00:00Z&bucket=hour")
    print("These numbers are fictional demo data, not the attendance of any real masjid.")


if __name__ == "__main__":
    main()
