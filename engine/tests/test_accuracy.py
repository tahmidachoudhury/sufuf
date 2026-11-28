import engine.__main__ as engine_main
from engine import accuracy, config
from engine.__main__ import no_detector
from engine.tests.test_engine import bright_blobs, make_vertical_clip, write_config


def setup_clips(tmp_path, rows):
    clips = tmp_path / "clips"
    clips.mkdir()
    up = list(range(220, 20, -8))
    make_vertical_clip(clips / "up.avi", up)                       # one crossing upwards
    make_vertical_clip(clips / "up-down.avi", up + up[::-1])       # up, then back down
    (clips / "ground_truth.csv").write_text("clip,in_count,out_count,notes\n" + rows, encoding="utf-8")
    return clips


def test_evaluate_with_a_working_detector(tmp_path):
    # Default config: inside is "right" (the lower side), so going up counts as out.
    clips = setup_clips(tmp_path, "up.avi,0,1,one person\nup-down.avi,1,1,turn back\n")
    cfg = config.load(write_config(tmp_path))
    results = accuracy.evaluate(clips, cfg, detect=bright_blobs)
    assert [(r.pred_in, r.pred_out) for r in results] == [(0, 1), (1, 1)]
    assert accuracy.passed(results)
    assert "All targets met." in accuracy.table(results)


def test_per_clip_config_overrides_default(tmp_path):
    clips = setup_clips(tmp_path, "up.avi,1,0,inside is up here\n")
    # Same line, but this doorway's inside is the upper side.
    own = write_config(tmp_path, source_value="0").read_text().replace("inside: right", "inside: left")
    (clips / "up.yaml").write_text(own, encoding="utf-8")
    results = accuracy.evaluate(clips, config.load(write_config(tmp_path)), detect=bright_blobs)
    assert (results[0].pred_in, results[0].pred_out) == (1, 0)


def test_a_clip_yaml_with_only_the_line_keeps_the_rest_of_the_config(tmp_path):
    clips = setup_clips(tmp_path, "up.avi,1,0,inside is up here\n")
    (clips / "up.yaml").write_text("counting_line:\n  line: [[0.1, 0.5], [0.9, 0.5]]\n  inside: left\n",
                                   encoding="utf-8")
    default = config.load(write_config(tmp_path))
    default.tracker["max_distance"] = 1   # a tuning setting from --config: no track survives a step
    results = accuracy.evaluate(clips, default, detect=bright_blobs)
    assert (results[0].pred_in, results[0].pred_out) == (0, 0)   # the clip used --config's tracker
    assert accuracy.clip_config(default, clips / "up.yaml").counting_line.inside == "left"


def test_a_clip_line_without_an_inside_side_keeps_the_one_from_config(tmp_path):
    own = tmp_path / "door.yaml"
    own.write_text("counting_line:\n  line: [[0.2, 0.6], [0.8, 0.6]]\n", encoding="utf-8")
    default = config.load(write_config(tmp_path))          # inside: right
    line = accuracy.clip_config(default, own).counting_line
    assert line.points == ((0.2, 0.6), (0.8, 0.6)) and line.inside == "right"


def test_missed_entries_and_exits_do_not_cancel_out():
    blind = accuracy.ClipResult("busy.mp4", true_in=10, true_out=10, pred_in=0, pred_out=0)
    assert blind.net_error_pct == 0            # the net count alone would call this perfect
    assert blind.crossings_error_pct == 1.0
    assert not accuracy.passed([blind])
    assert "| 100.0% | no |" in accuracy.table([blind])


def test_missed_counts_fail_the_targets(tmp_path):
    clips = setup_clips(tmp_path, "up.avi,0,1,\n")
    results = accuracy.evaluate(clips, config.load(write_config(tmp_path)), detect=no_detector)
    assert results[0].net_error_pct == 1.0
    assert not accuracy.passed(results)


def test_excel_csv_with_bom_is_read(tmp_path):
    path = tmp_path / "ground_truth.csv"
    path.write_bytes("﻿clip,in_count,out_count,notes\r\na.mp4,3,2,\r\n".encode("utf-8"))
    assert accuracy.read_ground_truth(path) == [("a.mp4", 3, 2)]


def test_bad_ground_truth_fails_loudly(tmp_path):
    import pytest

    path = tmp_path / "ground_truth.csv"
    path.write_text("name,in,out\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing the columns"):
        accuracy.read_ground_truth(path)
    path.write_text("clip,in_count,out_count,notes\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no clips"):
        accuracy.read_ground_truth(path)


def test_missing_clip_is_named(tmp_path):
    import pytest

    clips = setup_clips(tmp_path, "Door2.mp4,1,0,\n")
    with pytest.raises(ValueError, match="Door2.mp4"):
        accuracy.evaluate(clips, config.load(write_config(tmp_path)))


def test_net_error_uses_total_crossings():
    r = accuracy.ClipResult("c", true_in=10, true_out=10, pred_in=11, pred_out=10)
    assert r.net_error_pct == 0.05
    assert accuracy.ClipResult("c", 0, 0, 0, 0).net_error_pct == 0
    assert accuracy.ClipResult("c", 0, 0, 1, 0).net_error_pct == 1


def test_cli_writes_markdown_and_fails_on_missed_counts(tmp_path, monkeypatch):
    import pytest

    # The CLI builds the real detector from config; swap in one that sees nobody.
    monkeypatch.setattr(engine_main, "load_detector", lambda _settings: no_detector)
    clips = setup_clips(tmp_path, "up.avi,0,1,\n")
    out = tmp_path / "accuracy.md"
    with pytest.raises(SystemExit) as exit_info:
        accuracy.main(["--clips", str(clips), "--config", str(write_config(tmp_path)), "--markdown", str(out)])
    assert exit_info.value.code == 1
    text = out.read_text()
    assert text.startswith("# Accuracy results") and "| up.avi | 0 / 0 | 1 / 0 |" in text
