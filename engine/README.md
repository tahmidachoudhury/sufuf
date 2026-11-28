# Counting engine

Reads a doorway video feed, follows each person across frames and counts them in and out as they cross a line drawn across the doorway. Person detection (#11) is not in yet, so on real video it sees nobody and counts nothing. Everything after detection works and is tested.

The frame loop in `__main__.py` runs:

1. `source.py` reads a frame from a webcam, a file or a stream (#10).
2. `detect(frame)` returns person boxes. It is a placeholder until #11.
3. `tracker.py` gives each person a stable ID and keeps a short trail of positions (#12).
4. `counter.py` turns tracks that cross the counting line into `in` and `out` events (#14). Each event goes to the `on_event` callback, which is where the API client (#15) hooks in.

## Setup

Python 3.11 or later. From the repo root:

```
python -m venv .venv
.venv/Scripts/activate        # Windows; on macOS or Linux: source .venv/bin/activate
pip install -r engine/requirements.txt
```

If pip fails with `CERTIFICATE_VERIFY_FAILED` on Windows, add `--use-feature=truststore` so it uses the Windows certificate store.

## Run

```
python -m engine --config engine/config.yaml           # headless
python -m engine --config engine/config.yaml --debug   # local window with the overlay; q or Esc quits
```

`source` in `config.yaml` takes a webcam index (`0`), a video file path, or a stream URL (`rtsp://...`, or an `http://` MJPEG feed from a phone camera app). A file plays to the end and the engine exits. A webcam or stream that drops after working is reopened with backoff, from 0.5 seconds up to 10. A source that never opens (wrong index, bad URL, misspelt path) exits with an error.

Set the API key in the `SUFUF_API_KEY` environment variable rather than in the file.

## How counting works

The counting line is two points in `config.yaml`, in coordinates from 0 to 1, plus which side is inside. Left and right are as seen on screen looking from the first point to the second, so for a line drawn left to right, `left` is the upper side.

A crossing counts once a track has spent `min_frames` frames on the other side. Inside a band of `band_px` either side of the line a track belongs to neither side, so someone standing on the line does not flicker in and out. Someone who steps into the doorway and turns back produces nothing, or an `in` and an `out` that cancel. People walking past beyond the ends of the line are ignored.

The tracker matches each detection to the nearest track within `max_distance` pixels. A person hidden for up to `max_missed` frames, for example behind the door frame, keeps their ID.

## Accuracy test

Once there is footage (#5) and a detector (#11):

```
python -m engine.accuracy --clips PATH/TO/clips --markdown docs/accuracy.md
```

The clips folder holds the videos and `ground_truth.csv` (`clip,in_count,out_count,notes`). Put a `<clip name>.yaml` next to a clip to give that doorway its own counting line. The script prints predicted against true counts per clip and exits 1 if the targets (net error within 10% per clip, 5% overall) are missed. To find slow parts of the frame loop, run it under `python -m cProfile -s cumtime -m engine.accuracy ...`.

## Privacy

Frames never leave the process. The debug window is local only, and nothing is written to disk.

## Tests

```
python -m pytest engine
```

The tests make their own synthetic clips, so no footage is needed.
