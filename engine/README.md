# Counting engine

Reads a doorway video feed, detects and follows each person across frames, and counts them in and out as they cross a line drawn across the doorway.

The frame loop in `__main__.py` runs:

1. `source.py` reads a frame from a webcam, a file or a stream (#10).
2. `detector.py` finds people with YOLOv8n through `ultralytics`, as ADR 0001 decides (#11).
3. `tracker.py` gives each person a stable ID and keeps a short trail of positions (#12).
4. `counter.py` turns tracks that cross the counting line into `in` and `out` events (#14).
5. `event_sender.py` posts each event to the API from a background thread (#15).

`calibration.py` is the window where the operator draws the counting line (#13).

## Setup

Python 3.11 or later. From the repo root:

```
python -m venv .venv
.venv/Scripts/activate        # Windows; on macOS or Linux: source .venv/bin/activate
pip install -r engine/requirements.txt
```

The requirements pull in the CPU-only build of PyTorch, which is still a few hundred MB.

If pip fails with `CERTIFICATE_VERIFY_FAILED` on Windows, add `--use-feature=truststore` so it uses the Windows certificate store.

The YOLOv8n weights (`yolov8n.pt`, 6 MB) download into the working directory on first run, and git ignores them. If that download fails with the same certificate error, fetch the file yourself:

```
curl -L -o yolov8n.pt https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8n.pt
```

## Run

```
python -m engine --config engine/config.yaml           # headless
python -m engine --config engine/config.yaml --debug   # local window with the overlay; q or Esc quits
python -m engine --config engine/config.yaml --debug --raw   # the same over the real image: your own screen only
```

`source` in `config.yaml` takes a webcam index (`0`), a video file path, or a stream URL (`rtsp://...`, or an `http://` MJPEG feed from a phone camera app). A file plays to the end and the engine exits. A webcam or stream that drops after working is reopened with backoff, from 0.5 seconds up to 10. A source that never opens (wrong index, bad URL, misspelt path) exits with an error.

A live source (a webcam or a stream) is read on its own thread, which keeps only the newest frame: when the engine is slower than the camera, it skips the frames it had no time for instead of falling behind, so the count stays within a frame or two of what the camera sees. Skipped frames make people move further between the frames the engine does see: if it runs at well under half the camera's frame rate, lower the frame rate in the camera app or raise `tracker.max_distance`. A stream URL opens with FFmpeg and gives up on a read after 5 seconds without data, so a phone that leaves the Wi-Fi is reconnected instead of freezing the engine. After a reconnect, tracking starts afresh, since positions from before the gap cannot be trusted; counts are kept. On frames wider than 640 pixels the detector still works on the full frame, so `roi` and `imgsz` behave as set, but its boxes are scaled to 640 wide before tracking and counting, because the tracker and counter settings are in pixels of a 640-wide frame: a 1080p phone counts the same as a 640x480 webcam.

## Calibrate a doorway

```
python -m engine --calibrate
```

This grabs a frame from the configured source and opens it in a window. Click the start and end of the counting line, then press `L` or `R` to say which side of the arrow is inside the masjid. `C` clears the points and Esc cancels. The line is saved into the `counting_line` block of `config.yaml`, in coordinates from 0 to 1, so it still fits if the camera resolution changes. That block is replaced; the rest of the file, comments included, is left as it is. A config with no counting line yet works too. Redo it whenever the camera moves.

## Sending crossings to the API

The engine posts each crossing to `POST /api/v1/masjids/{masjid_id}/events` on the API in `api/` (see `docs/api.md`). Set the URL in `config.yaml` (`api.url`, without `/api/v1`) or `SUFUF_API_URL`, and the camera key in `SUFUF_API_KEY`. Without both, it still counts and logs crossings but sends nothing.

Sending happens on a background thread, so a slow network never stalls the video. Crossings go in batches (every second, or every 10), keep the time they happened, and carry an `event_id` made of a session id drawn at start-up plus a sequence number, so a resent batch is not counted twice. If the API is down or returns a 5xx, the batch is kept and retried with backoff from 1 to 10 seconds. A 401, 403 or 404 (wrong camera key, masjid not registered yet) is logged as an error and retried the same way, since those get fixed while the engine runs. A 400, 413 or 422 means the request itself is wrong, so that batch is logged and dropped. On exit the engine waits up to 10 seconds for queued crossings to go out. Queued crossings live in memory, so any still unsent when the engine stops are lost.

`python -m engine.accuracy` never sends anything.

## Detection and speed

The `detector` section of `config.yaml` sets the confidence threshold and three ways to trade accuracy for speed: `imgsz` (inference size), `every_n` (detect on every Nth frame; skipped frames are shown but not tracked or counted) and `roi` (crop to a box around the doorway). Only the person class is detected. `--debug` logs the frame rate once a second.

Measured on an Intel Core Ultra 9 288V laptop CPU over OpenCV's `vtest.avi` sample, resized to 640x480:

| Setting | Detector FPS | p95 per frame |
|---|---|---|
| `imgsz: 640` (default) | 21 | 53 ms |
| `imgsz: 320` | 45 | 25 ms |
| `imgsz: 640` with `roi` on the middle half | 23 | 49 ms |

The whole engine (detection, tracking and counting) ran the clip at about 19 FPS with the defaults, above the 15 FPS target in ADR 0001. If a PC falls short, set `roi` around the doorway first, then try `imgsz: 320` or `every_n: 2`.

## How counting works

The counting line is two points in `config.yaml`, in coordinates from 0 to 1, plus which side is inside. Left and right are as seen on screen looking from the first point to the second, so for a line drawn left to right, `left` is the upper side.

A crossing counts once a track has spent `min_frames` frames on the other side. Inside a band of `band_px` either side of the line a track belongs to neither side, so someone standing on the line does not flicker in and out. Someone who steps into the doorway and turns back produces nothing, or an `in` and an `out` that cancel. People walking past beyond the ends of the line are ignored.

The tracker matches each detection to the nearest track within `max_distance` pixels. A person hidden for up to `max_missed` frames, for example behind the door frame, keeps their ID.

## Accuracy test

Once there is footage (#5):

```
python -m engine.accuracy --clips PATH/TO/clips --markdown docs/accuracy.md
```

The clips folder holds the videos and `ground_truth.csv` (`clip,in_count,out_count,notes`). Put a `<clip name>.yaml` next to a clip to give that doorway its own counting line: it only needs the `counting_line` section, and anything it leaves out comes from `--config`. The script prints predicted against true counts per clip and exits 1 if the targets are missed: net error within 10% per clip and 5% overall, and on every clip the number of crossings seen within 10% of the true number, since missed entries and missed exits cancel out in the net count. To find slow parts of the frame loop, run it under `python -m cProfile -s cumtime -m engine.accuracy ...`.

## Privacy

Frames never leave the process and nothing is written to disk. The debug window is local only, and private by default: nothing from the camera is shown, only a plain background with each detected person as a solid silhouette, the line, the tracks and the counts, so it can be projected. `--debug --raw` shows the camera image itself, for setting up on your own screen only. Stream passwords in `source` are kept out of the engine's own logs. `detector.model` must be a weights file on the device or the bare name of official weights such as `yolov8n.pt`: a URL, which ultralytics would use as a remote inference server, is refused. Stream URLs need an OpenCV built with FFmpeg, as the pip wheels are. See docs/privacy.md.

## Tests

```
python -m pytest engine
```

The tests make their own synthetic clips and use a stand-in for YOLO, so no footage is needed. One test loads the real model and is skipped unless `yolov8n.pt` is in the working directory.
