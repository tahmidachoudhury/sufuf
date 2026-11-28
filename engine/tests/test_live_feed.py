"""A live feed (a phone over Wi-Fi) stays current, recovers cleanly, and any resolution counts the same."""
import threading
import time

import cv2
import numpy as np
import pytest

import engine.__main__ as engine_main
from engine import config, source
from engine.source import LatestFrame, VideoSource


class FastSource:
    """Stands in for VideoSource: sends numbered frames faster than the loop reads them."""

    reconnects = 0

    def __init__(self, count=200, error=None, delay=0.0):
        self.count, self.error, self.delay = count, error, delay
        self.released = threading.Event()

    def frames(self):
        try:
            for i in range(self.count):
                if self.delay:
                    time.sleep(self.delay)
                yield i
            if self.error:
                raise self.error
        finally:
            self.released.set()


def test_a_slow_loop_gets_the_newest_frame_not_a_backlog():
    feed = LatestFrame(FastSource(count=200))
    seen = []
    for frame in feed.frames():
        seen.append(frame)
        time.sleep(0.02)        # the loop is far slower than the source
    assert seen == sorted(seen)           # never older than the frame before
    assert seen[-1] == 199                # it catches up with the end
    assert len(seen) < 100                # old frames were skipped, not queued
    assert feed.dropped > 0


def test_a_fast_loop_keeps_up_in_order():
    seen = list(LatestFrame(FastSource(count=20, delay=0.005)).frames())
    assert seen[-1] == 19 and seen == sorted(seen)


def test_the_source_error_reaches_the_loop():
    with pytest.raises(RuntimeError, match="could not open"):
        list(LatestFrame(FastSource(count=0, error=RuntimeError("could not open video source"))).frames())


def test_stopping_the_loop_stops_the_reader_and_releases_the_camera():
    fake = FastSource(count=10_000, delay=0.001)
    for frame in LatestFrame(fake).frames():
        if frame > 5:
            break
    assert fake.released.wait(timeout=2)


def test_streams_open_with_ffmpeg_and_read_timeouts(monkeypatch):
    opened = []

    class Capture:
        def __init__(self, *args):
            opened.append(args)

        def isOpened(self):
            return False

        def release(self):
            pass

    monkeypatch.setattr(source.cv2, "VideoCapture", Capture)
    VideoSource("http://192.168.43.1:8080/video")._open()
    VideoSource(0)._open()
    url_args, webcam_args = opened
    assert url_args[1] == cv2.CAP_FFMPEG
    timeouts = dict(zip(url_args[2][::2], url_args[2][1::2]))
    assert timeouts == {cv2.CAP_PROP_OPEN_TIMEOUT_MSEC: 5000, cv2.CAP_PROP_READ_TIMEOUT_MSEC: 5000}
    assert webcam_args == (0,)


def test_reconnects_are_counted(monkeypatch):
    script = [["a"], None, ["b"]]   # works, drops, fails to reopen once, comes back

    class Capture:
        def __init__(self, *_args):
            self.step = script.pop(0)

        def isOpened(self):
            return self.step is not None

        def read(self):
            return (True, self.step.pop(0)) if self.step else (False, None)

        def release(self):
            pass

    monkeypatch.setattr(source.cv2, "VideoCapture", Capture)
    monkeypatch.setattr(source.time, "sleep", lambda _s: None)
    video = VideoSource(0)
    frames = video.frames()
    assert next(frames) == "a" and video.reconnects == 0
    assert next(frames) == "b" and video.reconnects == 1


CONFIG = """
source: {source}
counting_line:
  line: [[0.0, 0.5], [1.0, 0.5]]
  inside: right
masjid_id: test
camera_id: door
"""


def load(tmp_path, source_value):
    path = tmp_path / "config.yaml"
    path.write_text(CONFIG.format(source=source_value), encoding="utf-8")
    return config.load(path)


class PassThrough:
    """LatestFrame without the thread: every frame, in order, with its generation."""

    def __init__(self, source):
        self.source, self.generation = source, 0

    def frames(self):
        for frame in self.source.frames():
            self.generation = self.source.reconnects
            yield frame

    def close(self):
        pass


class ScriptedLive:
    """Stands in for a live VideoSource that drops after `drop_after` frames and comes back."""

    def __init__(self, frames, drop_after):
        self._frames, self._drop_after = frames, drop_after
        self.is_file = False
        self.reconnects = 0
        self.fps = 30.0

    def frames(self):
        for i, frame in enumerate(self._frames):
            if i == self._drop_after:
                self.reconnects += 1
            yield frame

    def release(self):
        pass


def blank(h=240, w=320, mark=0):
    frame = np.zeros((h, w, 3), np.uint8)
    frame[0, 0] = mark   # which side of the gap the frame comes from
    return frame


def test_tracks_start_afresh_after_the_stream_comes_back(tmp_path, monkeypatch):
    # Before the drop someone stands above the line; after it, someone else stands just below,
    # close enough to be matched to the old track. Without a reset that reads as a crossing.
    frames = [blank(mark=0) for _ in range(6)] + [blank(mark=1) for _ in range(6)]
    live = ScriptedLive(frames, drop_after=6)
    monkeypatch.setattr(engine_main, "VideoSource", lambda _source: live)
    monkeypatch.setattr(engine_main, "LatestFrame", PassThrough)
    before = [(150, 80, 170, 100, 1.0)]     # centre y 90, above the line at y 120
    after = [(150, 135, 170, 155, 1.0)]     # centre y 145, below it, 55 px away

    def detect(frame):
        return after if frame[0, 0, 0] else before

    result = engine_main.run(load(tmp_path, 0), detect=detect)
    assert result.frames == 12
    assert result.counts == {"in": 0, "out": 0}


def test_wide_frames_are_detected_in_full_and_tracked_at_640(tmp_path):
    clip = tmp_path / "wide.avi"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10, (1280, 720))
    for _ in range(3):
        writer.write(np.zeros((720, 1280, 3), np.uint8))
    writer.release()
    shapes = []

    def detect(frame):
        shapes.append(frame.shape[:2])
        return []

    engine_main.run(load(tmp_path, clip), detect=detect)
    assert shapes == [(720, 1280)] * 3   # the detector sees every pixel; roi and imgsz still apply


def test_a_person_moving_fast_in_1080p_is_still_counted(tmp_path, monkeypatch):
    # 90 px a frame at 1920 wide is 30 px at the 640 the settings were tuned for: one track,
    # one crossing. Without scaling, every step is past max_distance and nothing counts.
    ys = list(range(100, 1000, 90))
    frames = []
    for y in ys:
        f = np.zeros((1080, 1920, 3), np.uint8)
        f[y - 40:y + 40, 900:980] = 255
        frames.append(f)
    live = ScriptedLive(frames, drop_after=-1)
    monkeypatch.setattr(engine_main, "VideoSource", lambda _source: live)
    monkeypatch.setattr(engine_main, "LatestFrame", PassThrough)

    def bright(frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        _, mask = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        return [(x, y, x + w, y + h, 1.0) for x, y, w, h in map(cv2.boundingRect, contours)]

    result = engine_main.run(load(tmp_path, 0), detect=bright)
    assert result.counts == {"in": 1, "out": 0}


def test_the_frame_from_before_a_gap_is_not_taken_for_one_after_it():
    # The loop takes the frame from before the gap only after the source has reconnected: it
    # must still be told that frame belongs to the old connection.
    bumped, go = threading.Event(), threading.Event()

    class Source:
        reconnects = 0

        def frames(self):
            yield "before"
            self.reconnects = 1   # the stream dropped and came back
            bumped.set()
            go.wait(timeout=5)
            yield "after"

    feed = LatestFrame(Source())
    feed.start()
    assert bumped.wait(timeout=5)
    frames = feed.frames()
    assert (next(frames), feed.generation) == ("before", 0)
    go.set()
    assert (next(frames), feed.generation) == ("after", 1)


def test_stopping_ends_the_retry_loop_of_an_offline_camera(monkeypatch):
    class Capture:
        def __init__(self, *_args):
            pass

        def isOpened(self):
            return False

        def release(self):
            pass

    monkeypatch.setattr(source.cv2, "VideoCapture", Capture)
    video = VideoSource(0)
    video.ever_opened = True    # it worked once and has now dropped: it would retry forever
    feed = LatestFrame(video)
    feed.start()
    time.sleep(0.05)
    feed.close(timeout=2)
    assert not feed._thread.is_alive()


def test_a_stream_that_reconnected_before_the_first_frame_is_not_reset_later(tmp_path, monkeypatch):
    # The first frame already comes from connection 1: the second frame of that same connection
    # must not wipe the tracks, or this person's crossing is lost.
    ys = [100, 135, 140, 145, 150, 155]   # above the line (y 120) on the first frame, below after
    frames = []
    for y in ys:
        f = np.zeros((240, 320, 3), np.uint8)
        f[y - 10:y + 10, 150:170] = 255
        frames.append(f)
    live = ScriptedLive(frames, drop_after=0)   # reconnects before the very first frame
    monkeypatch.setattr(engine_main, "VideoSource", lambda _source: live)
    monkeypatch.setattr(engine_main, "LatestFrame", PassThrough)

    def bright(frame):
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        _, mask = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        return [(x, y, x + w, y + h, 1.0) for x, y, w, h in map(cv2.boundingRect, contours)]

    result = engine_main.run(load(tmp_path, 0), detect=bright)
    assert result.counts == {"in": 1, "out": 0}
