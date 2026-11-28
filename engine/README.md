# Counting engine

Reads a doorway video feed and, once detection, tracking and counting land (#11, #12, #14), counts people going in and out and sends the crossings to the API (#15). For now it is the frame loop: it reads any video source, survives the stream dropping, and shows a debug overlay.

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

## Privacy

Frames never leave the process. The debug window is local only, and nothing is written to disk.

## Tests

```
python -m pytest engine
```

The tests generate their own synthetic clip, so no footage is needed.
