"""Give each detected person a stable ID from frame to frame.

A centroid tracker: each detection is matched to the nearest existing track, closest pairs
first, within `max_distance` pixels. A track that goes unmatched (someone hidden by the door
frame) keeps coasting along its last velocity for up to `max_missed` frames before it is
dropped, so a short occlusion keeps the same ID. If ADR 0001 picks ByteTrack instead, it
replaces this module and keeps the same Track output.
"""
import math
from collections import deque
from dataclasses import dataclass, field


@dataclass
class Track:
    id: int
    box: tuple
    centre: tuple
    velocity: tuple = (0.0, 0.0)
    missed: int = 0
    history: deque = field(default_factory=deque)

    def predicted(self):
        steps = self.missed + 1
        return (self.centre[0] + self.velocity[0] * steps, self.centre[1] + self.velocity[1] * steps)


def centre_of(box):
    x1, y1, x2, y2 = box[:4]
    return ((x1 + x2) / 2, (y1 + y2) / 2)


class CentroidTracker:
    def __init__(self, max_distance=80, max_missed=15, history=30):
        self.max_distance = max_distance
        self.max_missed = max_missed
        self.history = history
        self.tracks = {}
        self._next_id = 1

    def update(self, detections):
        """Feed this frame's detections as (x1, y1, x2, y2, conf) boxes.

        Returns the tracks seen this frame. Coasting tracks are kept internally but not
        returned, so nothing downstream acts on a guessed position.
        """
        centres = [centre_of(d) for d in detections]
        pairs = sorted(
            (math.dist(track.predicted(), c), tid, di)
            for tid, track in self.tracks.items()
            for di, c in enumerate(centres)
        )
        matched_tracks, matched_dets = set(), set()
        for dist, tid, di in pairs:
            if dist > self.max_distance:
                break
            if tid in matched_tracks or di in matched_dets:
                continue
            matched_tracks.add(tid)
            matched_dets.add(di)
            self._move(self.tracks[tid], detections[di], centres[di])

        for tid in list(self.tracks):
            if tid not in matched_tracks:
                track = self.tracks[tid]
                track.missed += 1
                if track.missed > self.max_missed:
                    del self.tracks[tid]

        for di, det in enumerate(detections):
            if di not in matched_dets:
                track = Track(self._next_id, tuple(det), centres[di], history=deque(maxlen=self.history))
                track.history.append(track.centre)
                self.tracks[track.id] = track
                self._next_id += 1

        return [t for t in self.tracks.values() if t.missed == 0]

    def _move(self, track, det, centre):
        steps = track.missed + 1
        track.velocity = ((centre[0] - track.centre[0]) / steps, (centre[1] - track.centre[1]) / steps)
        track.box, track.centre, track.missed = tuple(det), centre, 0
        track.history.append(centre)
