import cv2
import numpy as np
import pytest

from engine import config, source
from engine.__main__ import no_detector, run
from engine.overlay import draw

CONFIG = """
source: {source}
counting_line:
  line: [[0.1, 0.5], [0.9, 0.5]]
  inside: right
masjid_id: test
camera_id: door
api:
  url: http://localhost:3000/api/v1
  key: from-file
"""


def write_config(tmp_path, source_value="0", body=CONFIG):
    path = tmp_path / "config.yaml"
    path.write_text(body.format(source=source_value), encoding="utf-8")
    return path


def make_clip(path, frames=20, size=(160, 120)):
    """A short synthetic clip: a white square moving across a black frame."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, size)
    assert writer.isOpened()
    for i in range(frames):
        frame = np.zeros((size[1], size[0], 3), np.uint8)
        x = i * (size[0] - 20) // frames
        frame[50:70, x:x + 20] = 255
        writer.write(frame)
    writer.release()
    return path


def test_load_config(tmp_path, monkeypatch):
    monkeypatch.delenv("SUFUF_API_KEY", raising=False)
    cfg = config.load(write_config(tmp_path))
    assert cfg.source == 0
    assert cfg.counting_line.inside == "right"
    assert cfg.counting_line.to_pixels(641, 481) == [(64, 240), (576, 240)]
    assert config.CountingLine(((0, 0), (1, 1))).to_pixels(640, 480)[1] == (639, 479)
    assert cfg.api_key == "from-file"


def test_env_api_key_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("SUFUF_API_KEY", "from-env")
    assert config.load(write_config(tmp_path)).api_key == "from-env"


@pytest.mark.parametrize("value, expected", [
    (0, 0), ("1", 1), (-1, -1), (1.0, 1), ("clip.mp4", "clip.mp4"),
    ("rtsp://cam/stream", "rtsp://cam/stream"), ("/dev/video0", "/dev/video0"),
])
def test_parse_source(value, expected):
    assert config.parse_source(value) == expected


@pytest.mark.parametrize("line", [
    "[[0.1, 0.5]]", "[[0.1, 0.5], [1.5, 0.5]]", "[0.1, 0.5]", "[[0.1, a], [0.9, 0.5]]",
    "[[0.5, 0.5], [0.5, 0.5]]",
])
def test_bad_line_rejected(tmp_path, line):
    body = CONFIG.replace("[[0.1, 0.5], [0.9, 0.5]]", line)
    with pytest.raises(ValueError):
        config.load(write_config(tmp_path, body=body))


@pytest.mark.parametrize("old, new", [
    ("counting_line:\n  line: [[0.1, 0.5], [0.9, 0.5]]\n  inside: right", "counting_line: [[0.1, 0.5], [0.9, 0.5]]"),
    ("api:\n  url: http://localhost:3000/api/v1\n  key: from-file", "api: http://localhost:3000"),
    ("source: 0", "source: .inf"),
    ("source: 0", "source: 1.5"),
])
def test_malformed_config_is_a_clean_error(tmp_path, old, new):
    with pytest.raises(ValueError):
        config.load(write_config(tmp_path, body=CONFIG.replace("source: {source}", "source: 0").replace(old, new)))


@pytest.mark.parametrize("field", ["masjid_id: test", "camera_id: door"])
def test_ids_required(tmp_path, field):
    body = CONFIG.replace(field, field.split(":")[0] + ":")
    with pytest.raises(ValueError):
        config.load(write_config(tmp_path, body=body))


def test_missing_file_fails_fast():
    with pytest.raises(RuntimeError):
        next(source.VideoSource("does-not-exist.mp4").frames())


def test_live_source_that_never_opens_fails_fast(monkeypatch):
    FakeCapture.script = [None]
    monkeypatch.setattr(source.cv2, "VideoCapture", FakeCapture)
    with pytest.raises(RuntimeError):
        next(source.VideoSource(3).frames())


def test_undecodable_file_is_an_error(tmp_path, monkeypatch):
    clip = tmp_path / "broken.mp4"
    clip.write_bytes(b"x")
    FakeCapture.script = [[]]
    monkeypatch.setattr(source.cv2, "VideoCapture", FakeCapture)
    with pytest.raises(RuntimeError):
        next(source.VideoSource(str(clip)).frames())


class FakeCapture:
    """Plays a script of read results; None means the device fails to open."""

    script = []

    def __init__(self, _source, *_backend):
        self.step = FakeCapture.script.pop(0)

    def isOpened(self):
        return self.step is not None

    def read(self):
        if self.step:
            return True, self.step.pop(0)
        return False, None

    def get(self, _prop):
        return 0

    def release(self):
        pass


def test_live_source_reconnects_with_backoff(monkeypatch):
    # Open and give 2 frames, drop, fail to reopen twice, then come back with 1 frame.
    FakeCapture.script = [["a", "b"], None, None, ["c"]]
    sleeps = []
    monkeypatch.setattr(source.cv2, "VideoCapture", FakeCapture)
    monkeypatch.setattr(source.time, "sleep", sleeps.append)

    frames = source.VideoSource(0).frames()
    assert [next(frames) for _ in range(3)] == ["a", "b", "c"]
    assert sleeps == [0.5, 1.0, 2.0]


def test_backoff_is_capped(monkeypatch):
    # Works once, drops, then stays down for a while before coming back.
    FakeCapture.script = [["a"]] + [None] * 8 + [["x"]]
    sleeps = []
    monkeypatch.setattr(source.cv2, "VideoCapture", FakeCapture)
    monkeypatch.setattr(source.time, "sleep", sleeps.append)

    frames = source.VideoSource("rtsp://cam/stream").frames()
    assert [next(frames), next(frames)] == ["a", "x"]
    assert max(sleeps) == source.MAX_BACKOFF


def test_runs_a_clip_to_the_end(tmp_path):
    clip = make_clip(tmp_path / "clip.avi", frames=20)
    cfg = config.load(write_config(tmp_path, source_value=str(clip)))
    assert run(cfg, detect=no_detector).frames == 20


def make_vertical_clip(path, ys, size=(160, 240)):
    """A white square whose centre follows `ys`, one frame per value."""
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, size)
    for y in ys:
        frame = np.zeros((size[1], size[0], 3), np.uint8)
        frame[y - 10:y + 10, 70:90] = 255
        writer.write(frame)
    writer.release()
    return path


def bright_blobs(frame):
    """Stand-in detector for the synthetic clips: bounding boxes of bright regions."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, 127, 255, cv2.THRESH_BINARY)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return [(x, y, x + w, y + h, 1.0) for x, y, w, h in map(cv2.boundingRect, contours)]


def test_pipeline_counts_a_crossing_end_to_end(tmp_path):
    # Line across the middle (y = 120); the config says inside is "right", the lower side.
    up = list(range(220, 20, -8))
    clip = make_vertical_clip(tmp_path / "up.avi", up + list(reversed(up)))
    cfg = config.load(write_config(tmp_path, source_value=str(clip)))
    events = []
    result = run(cfg, detect=bright_blobs, on_event=events.append)
    assert result.counts == {"in": 1, "out": 1}
    assert [e.direction for e in events] == ["out", "in"]
    assert len({e.track_id for e in events}) == 1


def test_overlay_draws_line_boxes_and_tracks():
    from engine.tracker import CentroidTracker

    frame = np.zeros((100, 200, 3), np.uint8)
    line = config.CountingLine(points=((0.0, 0.5), (1.0, 0.5)))
    tracker = CentroidTracker()
    tracker.update([(140, 60, 160, 80, 1.0)])
    tracks = tracker.update([(150, 60, 170, 80, 1.0)])
    draw(frame, line, [(10, 30, 40, 90, 0.9)], tracks, {"in": 3, "out": 1}, 15.0)
    assert frame[50, 100].tolist() == [0, 255, 255]   # counting line
    assert frame[60, 10].tolist() == [0, 200, 0]      # box edge
    assert frame[70, 160].tolist() == [255, 128, 0]   # track centre
