"""python -m engine --calibrate and saving the counting line (#13)."""
import yaml

import engine.__main__ as engine_main
from engine import config
from engine.calibration import CountingLine as CalibratedLine
from engine.tests.test_engine import CONFIG, make_vertical_clip, write_config

ORIGINAL = (CONFIG.format(source="0") + "\n# Tracking settings\ntracker:\n  max_distance: 80\n")

def test_save_counting_line_rewrites_only_that_block(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("# my comment\n" + ORIGINAL, encoding="utf-8")
    config.save_counting_line(path, {"line": [[0.2, 0.3], [0.8, 0.35]], "inside": "left"})
    text = path.read_text(encoding="utf-8")
    assert "# my comment" in text and "# Tracking settings" in text
    raw = yaml.safe_load(text)
    assert raw["counting_line"] == {"line": [[0.2, 0.3], [0.8, 0.35]], "inside": "left"}
    assert raw["masjid_id"] == "test" and raw["tracker"] == {"max_distance": 80}
    assert config.load(path).counting_line.inside == "left"

def test_save_counting_line_adds_the_block_when_missing(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("source: 0\nmasjid_id: m\ncamera_id: c\n", encoding="utf-8")
    config.save_counting_line(path, {"line": [[0.1, 0.5], [0.9, 0.5]], "inside": "right"})
    assert config.load(path).counting_line.points == ((0.1, 0.5), (0.9, 0.5))

def test_calibrate_saves_what_the_operator_drew(tmp_path, monkeypatch):
    clip = make_vertical_clip(tmp_path / "door.avi", [120] * 5)
    path = write_config(tmp_path, source_value=str(clip))
    seen = []

    def fake_calibrate(frame):
        seen.append(frame.shape)
        return CalibratedLine((0.25, 0.4), (0.75, 0.45), "left")

    monkeypatch.setattr("engine.calibration.calibrate_frame", fake_calibrate)
    engine_main.main(["--config", str(path), "--calibrate"])
    assert seen == [(240, 160, 3)]
    line = config.load(path).counting_line
    assert line.points == ((0.25, 0.4), (0.75, 0.45)) and line.inside == "left"

def test_cancelled_calibration_leaves_the_config_alone(tmp_path, monkeypatch):
    clip = make_vertical_clip(tmp_path / "door.avi", [120] * 5)
    path = write_config(tmp_path, source_value=str(clip))
    before = path.read_text()
    monkeypatch.setattr("engine.calibration.calibrate_frame", lambda frame: None)
    engine_main.main(["--config", str(path), "--calibrate"])
    assert path.read_text() == before

def test_save_counting_line_when_the_file_lacks_a_trailing_newline(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("source: 0\nmasjid_id: m\ncamera_id: c\ncounting_line:\n  line: [[0.1, 0.5], [0.9, 0.5]]\n  inside: left",
                    encoding="utf-8")
    config.save_counting_line(path, {"line": [[0.2, 0.5], [0.8, 0.5]], "inside": "right"})
    text = path.read_text()
    assert text.count("inside:") == 1 and config.load(path).counting_line.inside == "right"
    assert not (tmp_path / "config.yaml.tmp").exists()

def test_calibrate_works_on_a_config_with_no_line_yet(tmp_path, monkeypatch):
    clip = make_vertical_clip(tmp_path / "door.avi", [120] * 5)
    path = tmp_path / "config.yaml"
    path.write_text(f"source: {clip}\nmasjid_id: m\ncamera_id: c\n", encoding="utf-8")
    monkeypatch.setattr("engine.calibration.calibrate_frame",
                        lambda frame: CalibratedLine((0.1, 0.5), (0.9, 0.5), "right"))
    engine_main.main(["--config", str(path), "--calibrate"])
    assert config.load(path).counting_line.inside == "right"
