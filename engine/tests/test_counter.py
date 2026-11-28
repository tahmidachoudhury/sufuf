from datetime import datetime, timezone

import pytest

from engine.counter import LineCounter

T = datetime(2026, 11, 28, 12, 30, tzinfo=timezone.utc)
# Horizontal line across a 640x480 frame. Upper side (smaller y) is "left", so inside.
LINE = ((40, 240), (600, 240))


def walk(counter, *paths):
    """Run tracks frame by frame. Each path is (track_id, [y, y, ...]) at x = 320 + id."""
    events = []
    for frame in range(max(len(p) for _, p in paths)):
        tracks = [(tid, (320 + tid, ys[frame])) for tid, ys in paths if frame < len(ys)]
        events += counter.update(tracks, T)
    return [(e.track_id, e.direction) for e in events]


def ramp(start, end, steps):
    return [round(start + (end - start) * i / (steps - 1)) for i in range(steps)]


def test_clean_crossing_inwards_and_outwards():
    c = LineCounter(LINE, inside="left")
    assert walk(c, (1, ramp(400, 100, 20))) == [(1, "in")]
    assert walk(LineCounter(LINE, inside="left"), (2, ramp(100, 400, 20))) == [(2, "out")]
    assert c.counts == {"in": 1, "out": 0}


def test_inside_right_flips_direction():
    c = LineCounter(LINE, inside="right")
    assert walk(c, (1, ramp(400, 100, 20))) == [(1, "out")]


def test_jitter_on_the_line_counts_nothing():
    c = LineCounter(LINE, band_px=10, min_frames=3)
    # Settles below, then hovers inside the band and flickers just over it for single frames.
    ys = [300] * 5 + [245, 235, 250, 232, 244, 238, 260, 225, 246] * 3 + [300] * 5
    assert walk(c, (1, ys)) == []


def test_brief_poke_across_counts_nothing():
    c = LineCounter(LINE, min_frames=3)
    ys = [300] * 5 + [200, 200] + [300] * 5   # two frames on the far side, below min_frames
    assert walk(c, (1, ys)) == []


def test_turn_back_after_crossing_cancels():
    c = LineCounter(LINE)
    ys = ramp(400, 150, 12) + ramp(150, 400, 12)
    assert walk(c, (1, ys)) == [(1, "in"), (1, "out")]
    assert c.counts["in"] - c.counts["out"] == 0


def test_two_people_crossing_together():
    c = LineCounter(LINE)
    events = walk(c, (1, ramp(400, 100, 20)), (2, ramp(410, 110, 20)))
    assert sorted(events) == [(1, "in"), (2, "in")]


def test_people_crossing_opposite_ways_at_once():
    c = LineCounter(LINE)
    events = walk(c, (1, ramp(400, 100, 20)), (2, ramp(100, 400, 20)))
    assert sorted(events) == [(1, "in"), (2, "out")]


def test_one_crossing_per_track_until_it_crosses_back():
    c = LineCounter(LINE)
    ys = ramp(400, 100, 15) + [100] * 30   # stays inside for a long time
    assert walk(c, (1, ys)) == [(1, "in")]


def test_track_first_seen_mid_doorway_does_not_count_its_first_side():
    c = LineCounter(LINE)
    assert walk(c, (1, [100] * 10)) == []


def test_walking_past_beyond_the_line_ends_counts_nothing():
    c = LineCounter(LINE)
    tracks_x = 620   # right of the segment's end at x = 600
    for y in ramp(400, 100, 20):
        assert c.update([(1, (tracks_x, y))], T) == []


def test_callback_and_timestamp():
    got = []
    c = LineCounter(LINE, on_event=got.append)
    walk(c, (1, ramp(400, 100, 20)))
    assert len(got) == 1 and got[0].timestamp == T and got[0].direction == "in"


def test_quick_crossing_right_after_appearing_counts():
    # Steps out from behind the door frame just below the line and crosses within two frames.
    c = LineCounter(LINE, min_frames=3)
    assert walk(c, (1, [260, 255] + [200] * 5)) == [(1, "in")]


def test_crossing_while_briefly_hidden_counts():
    c = LineCounter(LINE)
    walk(c, (1, [400, 350, 300]))
    c.prune([1])                       # tracker still holds track 1 while it is hidden
    c.update([], T)
    assert walk(c, (1, [180, 150, 120])) == [(1, "in")]


def test_dropped_tracks_are_forgotten():
    c = LineCounter(LINE)
    walk(c, (1, [400] * 5))
    c.prune([])
    assert c._states == {}


def test_zero_length_line_rejected():
    with pytest.raises(ValueError):
        LineCounter(((320, 240), (320, 240)))
    c = LineCounter(LINE)
    with pytest.raises(ValueError):
        c.line = ((5, 5), (5, 5))


def test_bad_inside_rejected():
    with pytest.raises(ValueError):
        LineCounter(LINE, inside="up")
