"""Turn tracks into in and out events when their centre crosses the counting line."""
import math
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class CrossingEvent:
    track_id: int
    direction: str  # "in" or "out"
    timestamp: datetime


@dataclass
class _TrackState:
    side: int = 0        # last side the track was settled on: -1, +1, or 0 before it settled
    candidate: int = 0   # side it is currently on, waiting to be confirmed
    frames: int = 0      # consecutive frames on the candidate side


class LineCounter:
    """Counts crossings of a line segment, given in pixels.

    A track settles on the first side it is seen on. A crossing counts once it has spent
    `min_frames` consecutive frames on the other side, which also means at most one crossing per
    track until it crosses back. Points inside the band (`band_px` either side of the line) or
    beyond the ends of the segment do not move a track to either side, so jitter on the line and
    people walking straight past the doorway produce nothing.

    Known limit: sides are measured against the full line, so a track that walks around the end
    of the segment and back into its span on the other side counts as a crossing. A doorway
    camera rarely sees that.
    """

    def __init__(self, line, inside="left", band_px=10, min_frames=3, on_event=None):
        if inside not in ("left", "right"):
            raise ValueError("inside must be 'left' or 'right'")
        self.line = line
        self.inside = inside
        self.band_px = band_px
        self.min_frames = min_frames
        self.on_event = on_event
        self.counts = {"in": 0, "out": 0}
        self._states = {}

    @property
    def line(self):
        return self._line

    @line.setter
    def line(self, line):
        (x1, y1), (x2, y2) = line
        if (x1, y1) == (x2, y2):
            raise ValueError(f"counting line has zero length in pixels: {line}")
        self._line = line

    def prune(self, live_ids):
        """Forget tracks the tracker has dropped. Hidden tracks it still holds keep their side."""
        for track_id in self._states.keys() - set(live_ids):
            del self._states[track_id]

    def side_of(self, point):
        """-1 for left, +1 for right, 0 inside the band or beyond the ends of the segment.

        Left and right are as seen on screen looking from the first point to the second. Image
        y grows downwards, so for a line drawn left to right, "left" is the upper side.
        """
        (x1, y1), (x2, y2) = self.line
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        px, py = point[0] - x1, point[1] - y1
        along = (px * dx + py * dy) / (length * length)
        if not 0 <= along <= 1:
            return 0
        cross = dx * py - dy * px
        if abs(cross) / length <= self.band_px:
            return 0
        return -1 if cross < 0 else 1

    def update(self, tracks, timestamp):
        """Feed this frame's tracks, as (track_id, (x, y)) pairs. Returns the new events."""
        events = []
        inside_side = -1 if self.inside == "left" else 1
        for track_id, centre in tracks:
            state = self._states.setdefault(track_id, _TrackState())
            side = self.side_of(centre)
            if side == 0:
                # In the band: keep counting frames only while still on the candidate side.
                state.frames = 0
                continue
            if state.side == 0:
                # First time on either side: that is where this person came from.
                state.side = state.candidate = side
                state.frames = 1
                continue
            if side == state.candidate:
                state.frames += 1
            else:
                state.candidate, state.frames = side, 1
            if state.frames < self.min_frames or side == state.side:
                continue
            direction = "in" if side == inside_side else "out"
            self.counts[direction] += 1
            event = CrossingEvent(track_id, direction, timestamp)
            events.append(event)
            if self.on_event:
                self.on_event(event)
            state.side = side
        return events
