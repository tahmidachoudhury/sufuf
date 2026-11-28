"""Privacy by design (#17): no image leaves the process, and the debug view shows no one."""
import re
from pathlib import Path

import cv2
import numpy as np
import pytest

from engine import config
from engine.__main__ import main, no_detector, run
from engine.detector import PersonDetector
from engine.overlay import SILHOUETTE_COLOUR, draw
from engine.source import describe
from engine.tracker import CentroidTracker

ENGINE = Path(__file__).resolve().parents[1]
LINE = config.CountingLine(points=((0.0, 0.5), (1.0, 0.5)))
PERSON = (100, 300, 160, 420, 0.9)


def noise(h=480, w=640, seed=0):
    return np.random.default_rng(seed).integers(0, 256, (h, w, 3), dtype=np.uint8)


def private_view(frame, detections=(PERSON,), tracks=()):
    return draw(frame, LINE, list(detections), list(tracks), {"in": 1, "out": 0}, 15.0)


def some_tracks():
    tracker = CentroidTracker()
    tracker.update([PERSON])
    return tracker.update([(104, 296, 164, 416, 0.9)])


@pytest.mark.parametrize("size", [(480, 640), (1280, 720), (1080, 1920)])
def test_private_view_keeps_nothing_from_the_camera(size):
    # Two completely different images with the same people in the same places give the same
    # picture, to the pixel: whatever the camera saw cannot be in it.
    first = private_view(noise(*size, seed=1), tracks=some_tracks())
    second = private_view(noise(*size, seed=2), tracks=some_tracks())
    assert (first == second).all()


def test_private_view_draws_each_person_as_a_solid_silhouette():
    frame = private_view(noise())
    inside = frame[320:400, 110:150].reshape(-1, 3)
    assert (inside == SILHOUETTE_COLOUR).all()


def test_raw_view_keeps_the_image():
    original = noise()
    frame = draw(original.copy(), LINE, [], [], {"in": 0, "out": 0}, 15.0, private=False)
    assert (frame[300:480] == original[300:480]).all()


def noisy_clip(path, frames=5, size=(160, 120)):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, size)
    for i in range(frames):
        writer.write(noise(size[1], size[0], seed=i))
    writer.release()
    return path


@pytest.fixture
def shown(monkeypatch):
    """Frames the debug window would have shown, without opening a window."""
    import engine.__main__ as engine_main

    frames = []
    monkeypatch.setattr(engine_main.cv2, "imshow", lambda _name, frame: frames.append(frame.copy()))
    monkeypatch.setattr(engine_main.cv2, "waitKey", lambda _delay: -1)
    monkeypatch.setattr(engine_main.cv2, "destroyAllWindows", lambda: None)
    return frames


def clip_config(tmp_path):
    clip = noisy_clip(tmp_path / "noise.avi")
    path = tmp_path / "config.yaml"
    path.write_text(f"source: {clip}\ncounting_line:\n  line: [[0.0, 0.5], [1.0, 0.5]]\n"
                    "masjid_id: test\ncamera_id: door\n", encoding="utf-8")
    return config.load(path)


def test_debug_window_shows_no_camera_pixels_by_default(tmp_path, shown):
    run(clip_config(tmp_path), debug=True, detect=no_detector)
    # Below the status bar (whose frame rate changes), every shown frame is identical although
    # every camera frame is different noise.
    assert len(shown) == 5
    assert all((f[30:] == shown[0][30:]).all() for f in shown)


def test_debug_window_with_raw_shows_the_image(tmp_path, shown):
    run(clip_config(tmp_path), debug=True, detect=no_detector, raw=True)
    assert len(shown) == 5
    assert not (shown[1][30:] == shown[0][30:]).all()


@pytest.mark.parametrize("argv", [["--raw"], ["--calibrate", "--debug"]])
def test_ambiguous_window_options_are_refused(argv):
    with pytest.raises(SystemExit) as stop:
        main(argv)
    assert stop.value.code == 2   # argparse: refused before anything opens


@pytest.mark.parametrize("url, shown_as", [
    ("http://user:secret@192.168.43.1:8080/video", "http://192.168.43.1:8080/***"),
    ("rtsp://admin:p/ss?w#rd@cam.local/stream", "rtsp://***"),
    ("http://192.168.43.1:8080/video?user=admin&pwd=secret", "http://192.168.43.1:8080/***"),
    ("http://192.168.43.1:8080/video?user=ali@mail.com&pwd=secret", "http://***"),
    ("rtsp://cam/s?pwd=p@ss", "rtsp://***"),
    ("rtsp://admin:123/secret@cam.local/stream", "rtsp://***"),
    ("rtsp://admin:p@secret/part@cam.local/live", "rtsp://***"),
    ("rtsp://10.0.0.9:554/user=admin_password=secret_channel=1.sdp", "rtsp://10.0.0.9:554/***"),
    ("clip.mp4", "clip.mp4"),
    (0, 0),
])
def test_stream_passwords_stay_out_of_logs(url, shown_as):
    assert describe(url) == shown_as


def test_a_source_that_fails_to_open_does_not_log_its_password(caplog):
    from engine.source import VideoSource

    with pytest.raises(RuntimeError) as error:
        list(VideoSource("http://user:secret@127.0.0.1:9/video").frames())
    assert "secret" not in str(error.value)
    assert "secret" not in caplog.text


def test_a_broken_config_line_is_not_quoted_back(tmp_path, caplog):
    path = tmp_path / "config.yaml"
    path.write_text('source: "rtsp://admin:secret@cam/live\nmasjid_id: x\n', encoding="utf-8")
    with pytest.raises(ValueError) as error:
        config.load(path)
    assert "secret" not in str(error.value) and "line" in str(error.value)
    assert error.value.__cause__ is None and error.value.__suppress_context__
    with pytest.raises(SystemExit) as stop:
        main(["--config", str(path)])
    assert stop.value.code == 1 and "secret" not in caplog.text


@pytest.mark.parametrize("model", ["http://triton.local:8000/yolo", "grpc://triton.local:8001/yolo",
                                   "http:\t//triton.local:8000/yolo", "weights/../yolo", "missing/yolov8n.pt"])
def test_remote_inference_is_refused_before_loading_anything(model):
    with pytest.raises(ValueError, match="not a URL"):
        PersonDetector(model=model)


def test_event_ids_say_nothing_about_the_track(monkeypatch):
    # Through the real wiring: what run_and_send hands the sender for a crossing.
    import engine.__main__ as engine_main
    from datetime import datetime, timezone
    from engine.counter import CrossingEvent

    sent = []

    class Sender:
        pending_count = 0

        def enqueue(self, direction, timestamp, event_id=None):
            sent.append(event_id)

        def close(self, timeout):
            pass

    monkeypatch.setattr(engine_main, "make_sender", lambda _cfg: Sender())
    when = datetime(2026, 11, 28, 12, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(engine_main, "run", lambda cfg, debug=False, on_event=None, raw=False:
                        [on_event(CrossingEvent(track, "in", when)) for track in (42, 7)])
    engine_main.run_and_send(None)
    assert len(sent) == 2 and all(re.fullmatch(r"[0-9a-f]{8}-\d{6}", event_id) for event_id in sent)


def test_what_reaches_the_network_is_only_the_crossing_fields(monkeypatch):
    # At the real boundary: the HTTP request the engine's sender builds for a crossing.
    import json
    import engine.event_sender as sender_mod
    from datetime import datetime, timezone
    from engine.event_sender import EventSender, EventSenderConfig

    bodies = []

    class Answer:
        status = 200

        def __init__(self, request):
            bodies.append(json.loads(request.data))
            self.events = len(bodies[-1]["events"])

        def read(self):
            return json.dumps({"accepted": self.events, "duplicates": 0, "before_reset": 0,
                               "masjid_id": "east"}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    monkeypatch.setattr(sender_mod, "urlopen", lambda request, timeout: Answer(request))
    sender = EventSender(EventSenderConfig(api_url="http://localhost:8000", api_key="k",
                                           masjid_id="east", camera_id="door", flush_interval=0.05))
    sender.enqueue("in", datetime(2026, 11, 28, 12, 30, tzinfo=timezone.utc), event_id="3f9a1c2e-000001")
    sender.close(timeout=2)
    assert bodies == [{"camera_id": "door", "events": [
        {"direction": "in", "timestamp": "2026-11-28T12:30:00Z", "event_id": "3f9a1c2e-000001"}]}]


# Anything that would write an image or open a connection. The event sender is the one module
# allowed to talk to the network, and it only ever builds the crossing events' JSON.
WRITES = re.compile(r"imwrite|imencode|VideoWriter|tofile|np\.save|save_?\w*\s*=\s*True|\.save\("
                    r"|open\([^)]*['\"]wb")
NETWORK = re.compile(r"urllib\.request|urlopen|http\.client|requests|httpx|socket")


def test_engine_code_never_writes_or_sends_images():
    # The code review of #17, kept as a test so a later change cannot quietly break it.
    for path in ENGINE.glob("*.py"):
        code = path.read_text(encoding="utf-8")
        assert not WRITES.search(code), path.name
        if path.name != "event_sender.py":
            assert not NETWORK.search(code), path.name
