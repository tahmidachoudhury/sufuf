# 0001: Vision stack for people counting

- Status: proposed
- Date: 2026-11-28

**TL;DR:** Detect people with YOLOv8n through `ultralytics` (to be added in #11), track them with the centroid tracker in `engine/tracker.py`, and count a track as an entry or exit when it crosses the counting line set in `engine/config.yaml`. The engine runs on OpenCV 5.1. The target is 15 FPS or better at 640x480 on a CPU. The spike measured about 29 FPS for detection on a 4-core Xeon VM with no GPU.

## Context

The engine watches a masjid entrance, detects each person, follows them across frames and records whether they went in or out. It runs in Python with OpenCV on a CPU, first on a local PC, then on a rented box at deployment (see the owner's comment on #2). The ticket asks for 15 FPS or better at 640x480. Merged or missed people give wrong counts, so accuracy on people walking side by side matters more than speed.

Two spikes back this ADR: #2 (`spikes/detector-bench/RESULTS.md`) and #3 (`spikes/doorway-line/RESULTS.md`). Both used openly licensed stand-in footage and photos, since the doorway clips from #5 are not filmed yet.

## Options considered

### Detector

Measured in #2 on an Azure VM (4-core Intel Xeon Platinum 8573C, 16 GB RAM, no GPU), over 300 frames of OpenCV's `vtest.avi`. Recall comes from a hand count of 4 frames with 28 people, so treat it as rough.

| Detector | FPS at 640x480 | p95 ms at 640x480 | FPS at 320x240 | Recall at 640x480 | Recall on zoomed crop (people about 1.5x bigger) |
|---|---|---|---|---|---|
| OpenCV HOG + SVM | 11.1 | 91.0 | 67.4 | 5/28 | 17/22 |
| MobileNet-SSD (`cv2.dnn`) | 24.9 | 40.5 | 24.9 | 3/28 | 14/22 |
| YOLOv8n (`ultralytics`) | 29.4 | 34.3 | 80.4 | 27/28 | 21/22 |

HOG + SVM is built in and needs no model download. It was the slowest at 640x480, found nobody at 320x240 (people fell below its 64x128 window), and often drew one box around two people.

MobileNet-SSD is small and CPU friendly, but it always runs at 300x300, so it gets no faster at lower resolutions or with a crop. It had the lowest recall and also merged pairs.

YOLOv8n was fastest at both resolutions and the most accurate. It was the only one that gave each person in a pair or group their own box. The costs are a PyTorch dependency (several hundred MB installed) and the AGPL-3.0 licence of `ultralytics` and its weights.

On YOLOv8n at 640x480, a crop to the middle half of the frame ran at 50.0 FPS, and detecting every 3rd frame ran at 88.1 FPS. Neither is needed at current speeds.

YOLO11n and an ONNX export run through `onnxruntime` were not benchmarked.

### Tracker

- **Centroid tracker** (nearest neighbour between frames). Small, has no dependencies, and works with any detector. The plain version can swap identities when people walk close together, which happens often at a door. Matching closest pairs first and letting unmatched tracks coast on their last velocity cuts down the swaps.
- **ByteTrack.** Ships with `ultralytics` (`model.track(..., tracker="bytetrack.yaml")`). A quick check during #2 ran at about 27 FPS with tracking and about 26 FPS without. It ties tracking to `ultralytics` and needs the `lap` package.
- **SORT.** Similar to ByteTrack, but a separate package with nothing extra to gain.

### Counting

A virtual line across the doorway. A track counts as an entry when its side of the line changes from outside to inside, and as an exit for the reverse. #3 tested how to get the line:

- **Automatic** (Canny plus probabilistic Hough, looking for two uprights and a lintel): a usable line in 7 of 15 test cases, only on flat, front-on doorways. It also found false doors in a close-up with no doorway.
- **Manual**: the operator clicks the two ends of the line, then the inside. It takes seconds and is saved as normalised coordinates.
- **Hybrid**: not worth building, since the automatic suggestion needs correcting about half the time.

## Decision

- **Detector:** YOLOv8n through `ultralytics`, at 640x480 on every frame, person class only, confidence 0.4. It is the only option that separated people walking side by side, and the fastest on CPU.
- **Tracker:** the centroid tracker in `engine/tracker.py` (#12). It matches each detection to the nearest track within `max_distance` pixels, closest pairs first. An unmatched track, for example someone hidden by the door frame, coasts along its last velocity for up to `max_missed` frames and keeps its ID. It outputs `Track` objects, so ByteTrack can replace it behind the same interface if #16 shows identity swaps.
- **Counting:** a manually calibrated line, as recommended in #3. It is stored per install under `counting_line` in `engine/config.yaml`, for example `line: [[0.1, 0.55], [0.9, 0.55]]` with `inside: left`. Coordinates are fractions of the frame size. `inside` is the side of the line looking from the first point to the second as seen on screen, so for a line drawn left to right, `left` is the upper side. `LineCounter` in `engine/counter.py` (#14) tests each track's box centre against the line. A crossing counts once the track has spent `min_frames` frames on the new side. Inside a dead band of `band_px` either side of the line, and beyond the ends of the line, a track belongs to neither side.
- **Target:** 15 FPS or better at 640x480 on the demo PC's CPU. Measured on the 4-core Xeon VM with no GPU: 29.4 FPS average and 34.3 ms p95 for detection alone. The centroid tracker is plain Python over a handful of tracks and was not measured separately. If the demo PC falls short, crop to the doorway first, then drop to 320x240.
- **Packages** (Python 3.11 or later), as pinned in `engine/requirements.txt`:

  ```
  numpy==2.4.6
  opencv-python==5.1.0.95
  PyYAML==6.0.4
  ```

  #11 adds the detector packages (`ultralytics` and the CPU build of `torch` from the PyTorch index). OpenCV 5 moved the HOG detector out of the main package, which does not matter because HOG is not used. The #2 benchmark ran on OpenCV 4.14, but YOLOv8n inference runs in PyTorch, so the OpenCV version should make little difference to the numbers.

## Consequences

- Detection is one `ultralytics` call. Tracking and counting are our own small modules with no extra dependencies, already covered by tests on synthetic clips.
- `ultralytics` depends on `opencv-python` itself. When #11 adds it, check that pip keeps OpenCV at 5.1.0.95 rather than swapping in another version.
- The install is large. PyTorch is several hundred MB even as the CPU build, which matters for the rented box. If it becomes a problem, export YOLOv8n to ONNX and run it with `onnxruntime` or `cv2.dnn`.
- `ultralytics` and the YOLOv8 weights are AGPL-3.0. That suits this open repo. A closed product on Sufuf would need an Ultralytics licence or a different model.
- Each install needs a one-off manual calibration. Moving the camera means redoing it.
- Once the #5 footage exists, revisit these:
  - Re-run the #2 benchmark and count crossings against ground truth.
  - Check backlight from an open door, which neither spike could test.
  - Check whether box centre or bottom centre gives cleaner crossings for the real camera angle.
  - Try YOLO11n.
