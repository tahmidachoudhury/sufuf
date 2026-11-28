# Detector benchmark results

**TL;DR:** Use YOLOv8n through `ultralytics` at 640x480. On a 4-core CPU with no GPU it ran at about 29 FPS and found 27 of 28 people in a small hand-checked sample. HOG (11 FPS) and MobileNet-SSD (25 FPS) were both slower, and they missed most people at this scale and merged people walking side by side into one box. Test footage was a public pedestrian clip, not a doorway, so the accuracy numbers are a rough guide only.

## How to run

```
./run.sh
```

This creates `.venv` on first run, installs `requirements.txt`, downloads the clip and models into `data/` (gitignored), runs every detector and prints the table below. Annotated sample frames go to `data/out/`. Without `run.sh` (on Windows, say): create a venv, `pip install -r requirements.txt`, then `python bench.py`.

## Setup

- Hardware: Azure VM, 4-core Intel Xeon Platinum 8573C, 16 GB RAM, no GPU. The owner will run the engine on a local PC, so absolute numbers will differ. The ranking should hold.
- Software: Python 3.12, `opencv-python` 4.14.0.94 (4.x on purpose, because OpenCV 5 moved the HOG people detector out of the main package), `ultralytics` 8.4.220, `torch` 2.15.0 CPU build. The VM has no `libGL`, so it ran the headless OpenCV wheel of the same version. This doesn't affect speed. On a machine with no display, install `libgl1` or swap in `opencv-python-headless` before running.
- Detectors:
  - OpenCV HOG + linear SVM people detector, `winStride=(8,8)`, `scale=1.05`, weight above 0.5
  - MobileNet-SSD (Caffe, VOC classes) through `cv2.dnn`, 300x300 input, confidence 0.4
  - YOLOv8n through `ultralytics`, network input matched to the frame size (640 or 320), person class only, confidence 0.4
- Footage: the first 300 frames of OpenCV's sample `vtest.avi`, resized to each test resolution. Timing covers detection only, not video decoding. Five warm-up frames are not timed.

## Speed

| Detector | Resolution | Mode | Avg FPS | p95 frame time (ms) |
|---|---|---|---|---|
| HOG+SVM | 640x480 | every frame | 11.1 | 91.0 |
| HOG+SVM | 640x480 | every 3rd frame | 33.3 | 90.2 |
| HOG+SVM | 640x480 | ROI crop (middle half) | 22.5 | 44.6 |
| MobileNet-SSD | 640x480 | every frame | 24.9 | 40.5 |
| MobileNet-SSD | 640x480 | every 3rd frame | 73.9 | 40.2 |
| MobileNet-SSD | 640x480 | ROI crop (middle half) | 25.0 | 40.3 |
| YOLOv8n | 640x480 | every frame | 29.4 | 34.3 |
| YOLOv8n | 640x480 | every 3rd frame | 88.1 | 34.1 |
| YOLOv8n | 640x480 | ROI crop (middle half) | 50.0 | 20.3 |
| HOG+SVM | 320x240 | every frame | 67.4 | 14.9 |
| MobileNet-SSD | 320x240 | every frame | 24.9 | 40.4 |
| YOLOv8n | 320x240 | every frame | 80.4 | 13.6 |

Two full runs gave numbers within about 3% of each other.

Detecting every 3rd frame triples throughput, but the p95 stays the same, because the frames that do run detection cost just as much. Boxes are reused for the two frames in between, so the tracker must cope with people moving further between updates.

The ROI crop (middle half of the width, standing in for a doorway) roughly halves the cost for HOG and YOLO. It does nothing for MobileNet-SSD, which always resizes its input to 300x300. The same applies to its flat cost at 320x240.

## Accuracy (hand count)

I counted people by eye in 4 sample frames (frames 40, 120, 200 and 280) and checked each detector's boxes. A box covering two people counts as one hit. Duplicate boxes and boxes on nothing count as false positives. That is 28 people in total, and 22 in the zoomed crops. The sample is small, so treat the percentages as rough.

People in the clip are only about 60 to 90 pixels tall at 640x480, much smaller than at a doorway. So I also ran the same frames as a zoomed crop (the right-hand 60% of the frame, upscaled to 640x480, so people are about 1.5 times bigger).

| Detector | 640x480 recall | 640x480 false positives | 320x240 recall | 320x240 false positives | Zoomed recall | Zoomed false positives |
|---|---|---|---|---|---|---|
| HOG+SVM | 5/28 (18%) | 1 | 0/28 (0%) | 1 | 17/22 (77%) | 2 |
| MobileNet-SSD | 3/28 (11%) | 0 | 3/28 (11%) | 0 | 14/22 (64%) | 1 |
| YOLOv8n | 27/28 (96%) | 0 | 25/28 (89%) | 0 | 21/22 (95%) | 0 |

- Side by side: YOLOv8n gave each person in a pair or group a separate box in every sample frame. HOG and MobileNet-SSD often drew one box around a pair, and at zoomed scale also made overlapping duplicates. For counting at a door, a merged pair counts as one person.
- Partial occlusion: YOLOv8n found a man half hidden by a lamp post and sign, but missed a person almost fully behind the sign. HOG found the half-hidden man in the zoomed crop. MobileNet-SSD missed both.
- Small people: HOG finds nothing below its 64x128 window, so it found nobody at 320x240. YOLOv8n lost a few distant people at 320x240 but kept everyone close to the camera.
- Backlight from an open door: not tested. The clip is outdoors in flat daylight. The doorway footage from #5 is needed.

## Recommendation for #1

Use YOLOv8n through `ultralytics` at 640x480, on every frame. It was the fastest of the three at both resolutions on this CPU, and the only one that reliably separated people walking side by side. Its tracker, ByteTrack, comes in the same package. If the demo PC is slower, try these in order:

1. Crop to a region around the doorway (about 1.7 times faster here).
2. Drop to 320x240 (about 2.7 times faster, with some loss on distant people, which matters less at a door).
3. Detect every 2nd frame.

Trade-offs:

- `ultralytics` pulls in PyTorch, several hundred MB installed even as the CPU build, against a few MB for HOG or MobileNet-SSD. Exporting to ONNX and running it with `onnxruntime` or `cv2.dnn` would remove that dependency. Not tried here.
- `ultralytics` and the YOLOv8 weights are AGPL-3.0. That suits an open hackathon repo. A closed commercial product needs an Ultralytics licence or a different model.
- YOLO11n was not tested. It should perform about the same and drops into the same code.
- All accuracy figures come from a non-doorway clip with small people. Re-check against the #5 footage before relying on them.

## Sources and licences

None of these files are committed. `bench.py` downloads them into `data/`.

- `vtest.avi`: OpenCV's sample data (`samples/data` in the opencv/opencv repo, Apache 2.0 licence). It looks like an excerpt of the PETS 2009 benchmark dataset.
- MobileNet-SSD Caffe model and prototxt: github.com/chuanqi305/MobileNet-SSD, MIT licence.
- `yolov8n.pt`: Ultralytics assets release v8.3.0, AGPL-3.0.
