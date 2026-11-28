from pathlib import Path

import numpy as np
import pytest

from engine import config
from engine.__main__ import run
from engine.detector import PERSON, PersonDetector
from engine.tests.test_engine import CONFIG, bright_blobs, make_vertical_clip, write_config


class FakeTensor(list):
    def tolist(self):
        return list(self)


class FakeBox:
    def __init__(self, xyxy, conf):
        self.xyxy = [FakeTensor(xyxy)]
        self.conf = conf


class FakeModel:
    """Records predict calls and returns fixed boxes, in the coordinates of the image it got."""

    def __init__(self, boxes):
        self.boxes = boxes
        self.calls = []

    def predict(self, image, **kwargs):
        self.calls.append((image.shape, kwargs))
        result = type("Result", (), {})()
        result.boxes = [FakeBox(xyxy, conf) for xyxy, conf in self.boxes]
        return [result]


FRAME = np.zeros((480, 640, 3), np.uint8)


def test_asks_for_people_only_with_config_settings():
    model = FakeModel([((10, 20, 50, 120), 0.8)])
    det = PersonDetector(model=model, confidence=0.55, imgsz=320)
    assert det(FRAME) == [(10, 20, 50, 120, 0.8)]
    shape, kwargs = model.calls[0]
    assert shape == (480, 640, 3)
    assert kwargs["classes"] == [PERSON] and kwargs["conf"] == 0.55 and kwargs["imgsz"] == 320
    assert kwargs["device"] == "cpu" and kwargs["verbose"] is False


def test_roi_crops_and_shifts_boxes_back():
    model = FakeModel([((10, 20, 50, 120), 0.9)])
    det = PersonDetector(model=model, roi=[0.25, 0.5, 0.75, 1.0])
    assert det(FRAME) == [(170, 260, 210, 360, 0.9)]
    assert model.calls[0][0] == (240, 320, 3)


def test_imgsz_rounds_up_to_a_multiple_of_32():
    assert PersonDetector(model=FakeModel([]), imgsz=300).imgsz == 320
    assert PersonDetector(model=FakeModel([]), imgsz=640).imgsz == 640


@pytest.mark.parametrize("kwargs", [
    {"confidence": 0}, {"confidence": 1.5},
    {"roi": [0.5, 0, 0.4, 1]}, {"roi": [0, 0, 1]}, {"roi": [0, 0, 1, 1.2]}, {"roi": [False, False, True, True]},
])
def test_bad_settings_rejected(kwargs):
    with pytest.raises(ValueError):
        PersonDetector(model=FakeModel([]), **kwargs)


def test_model_must_be_a_path():
    with pytest.raises(ValueError):
        PersonDetector(model=None)


def test_roi_too_small_for_the_frame_is_a_clear_error():
    det = PersonDetector(model=FakeModel([]), roi=[0.5, 0.5, 0.501, 0.6])
    with pytest.raises(ValueError, match="too small"):
        det(FRAME)


def test_missing_ultralytics_is_a_clear_error(monkeypatch):
    import builtins

    import engine.__main__ as engine_main

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "ultralytics":
            raise ImportError("No module named 'ultralytics'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(RuntimeError, match="pip install -r engine/requirements.txt"):
        engine_main.load_detector({"model": "yolov8n.pt"})


def test_from_config_leaves_every_n_to_the_frame_loop():
    det = PersonDetector.from_config({"model": FakeModel([]), "confidence": 0.3, "every_n": 3})
    assert det.confidence == 0.3


def with_detector_settings(tmp_path, source_value, settings):
    body = CONFIG + "detector:\n" + "".join(f"  {k}: {v}\n" for k, v in settings.items())
    return config.load(write_config(tmp_path, source_value=source_value, body=body))


def test_every_nth_frame_is_detected(tmp_path):
    clip = make_vertical_clip(tmp_path / "c.avi", [120] * 20)
    calls = []
    cfg = with_detector_settings(tmp_path, str(clip), {"every_n": 3})
    run(cfg, detect=lambda f: calls.append(1) or [])
    assert len(calls) == 7   # frames 1, 4, 7, 10, 13, 16, 19


def test_crossing_still_counts_when_skipping_frames(tmp_path):
    up = list(range(220, 20, -8))
    clip = make_vertical_clip(tmp_path / "up.avi", up)
    cfg = with_detector_settings(tmp_path, str(clip), {"every_n": 2})
    assert run(cfg, detect=bright_blobs).counts == {"in": 0, "out": 1}


@pytest.mark.parametrize("value", ["0", "1.5", "true", "'3'"])
def test_bad_every_n_rejected(tmp_path, value):
    cfg = with_detector_settings(tmp_path, "0", {"every_n": value})
    with pytest.raises(ValueError):
        run(cfg, detect=lambda f: [])


def test_accuracy_loads_the_model_once_for_shared_settings(tmp_path, monkeypatch):
    import engine.__main__ as engine_main
    from engine import accuracy

    clips = tmp_path / "clips"
    clips.mkdir()
    for name in ("a.avi", "b.avi"):
        make_vertical_clip(clips / name, [120] * 5)
    (clips / "ground_truth.csv").write_text("clip,in_count,out_count,notes\na.avi,0,0,\nb.avi,0,0,\n")
    loads = []
    monkeypatch.setattr(engine_main, "load_detector", lambda s: loads.append(s) or (lambda f: []))
    accuracy.evaluate(clips, config.load(write_config(tmp_path)))
    assert len(loads) == 1


WEIGHTS = Path("yolov8n.pt")


@pytest.mark.skipif(not WEIGHTS.exists(), reason="needs yolov8n.pt in the working directory")
def test_real_model_loads_and_finds_nobody_in_an_empty_frame():
    det = PersonDetector(model=str(WEIGHTS))
    assert det(FRAME) == []
