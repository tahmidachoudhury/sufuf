"""Throwaway benchmark of three CPU person detectors. Run: python bench.py

Downloads the models and the sample clip into data/ on first run, then times
HOG, MobileNet-SSD and YOLO at 640x480 and 320x240, tries every-Nth-frame
inference and a region-of-interest crop, prints a results table and saves
annotated sample frames to data/out/ for checking recall by eye.
"""

import json
import os
import platform
import sys
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
OUT = DATA / "out"

DOWNLOADS = {
    "vtest.avi": "https://github.com/opencv/opencv/raw/4.x/samples/data/vtest.avi",
    "MobileNetSSD_deploy.prototxt": "https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/master/deploy.prototxt",
    "mobilenet_iter_73000.caffemodel": "https://github.com/chuanqi305/MobileNet-SSD/raw/master/mobilenet_iter_73000.caffemodel",
    "yolov8n.pt": "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt",
}

RESOLUTIONS = [(640, 480), (320, 240)]
N_FRAMES = 300          # frames timed per run
WARMUP = 5
EVERY_N = 3             # cheap win 1: detect on every Nth frame, reuse boxes between
SAMPLE_FRAMES = [40, 120, 200, 280]   # frames saved for the hand count
CONF = 0.4
# Cheap win 2: only look at a doorway-sized region (middle half of the width).
ROI = (0.25, 0.0, 0.75, 1.0)          # x1, y1, x2, y2 as fractions of the frame
# The clip is a wide shot with small people. For the hand count, also try a
# zoomed crop (upscaled to 640x480) so people are closer to doorway size.
ZOOM = (0.4, 0.1, 1.0, 0.7)


def fetch():
    DATA.mkdir(exist_ok=True)
    for name, url in DOWNLOADS.items():
        path = DATA / name
        if not path.exists():
            print(f"downloading {name}")
            part = path.with_suffix(path.suffix + ".part")
            urllib.request.urlretrieve(url, part)
            part.rename(path)


def load_frames():
    cap = cv2.VideoCapture(str(DATA / "vtest.avi"))
    frames = []
    while len(frames) < N_FRAMES:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(frame)
    cap.release()
    return frames


class Hog:
    name = "HOG+SVM"

    def __init__(self):
        self.hog = cv2.HOGDescriptor()
        self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

    def detect(self, img):
        rects, weights = self.hog.detectMultiScale(img, winStride=(8, 8), padding=(8, 8), scale=1.05)
        return [(x, y, x + w, y + h, float(s)) for (x, y, w, h), s in zip(rects, np.ravel(weights)) if s > 0.5]


class MobileNetSsd:
    name = "MobileNet-SSD"
    PERSON = 15  # VOC class id

    def __init__(self):
        self.net = cv2.dnn.readNetFromCaffe(str(DATA / "MobileNetSSD_deploy.prototxt"),
                                            str(DATA / "mobilenet_iter_73000.caffemodel"))

    def detect(self, img):
        h, w = img.shape[:2]
        blob = cv2.dnn.blobFromImage(cv2.resize(img, (300, 300)), 0.007843, (300, 300), 127.5)
        self.net.setInput(blob)
        out = self.net.forward()[0, 0]
        boxes = []
        for _, cls, conf, x1, y1, x2, y2 in out:
            if int(cls) == self.PERSON and conf >= CONF:
                boxes.append((int(x1 * w), int(y1 * h), int(x2 * w), int(y2 * h), float(conf)))
        return boxes


class Yolo:
    name = "YOLOv8n"

    def __init__(self):
        from ultralytics import YOLO
        self.model = YOLO(str(DATA / "yolov8n.pt"))

    def detect(self, img):
        # Match the network input to the frame so 320x240 really runs at 320.
        imgsz = int(np.ceil(max(img.shape[:2]) / 32) * 32)
        res = self.model.predict(img, imgsz=imgsz, classes=[0], conf=CONF, device="cpu", verbose=False)[0]
        return [(*map(int, b.xyxy[0].tolist()), float(b.conf)) for b in res.boxes]


def roi_box(w, h):
    return int(ROI[0] * w), int(ROI[1] * h), int(ROI[2] * w), int(ROI[3] * h)


def run(det, frames, every_n=1, roi=False):
    """Time det over frames. Returns (avg fps, p95 ms, boxes per frame)."""
    h, w = frames[0].shape[:2]
    rx1, ry1, rx2, ry2 = roi_box(w, h) if roi else (0, 0, w, h)
    for f in frames[:WARMUP]:
        det.detect(f[ry1:ry2, rx1:rx2])
    times, all_boxes, boxes = [], [], []
    for i, f in enumerate(frames):
        t0 = time.perf_counter()
        if i % every_n == 0:
            boxes = [(x1 + rx1, y1 + ry1, x2 + rx1, y2 + ry1, s)
                     for x1, y1, x2, y2, s in det.detect(f[ry1:ry2, rx1:rx2])]
        times.append(time.perf_counter() - t0)
        all_boxes.append(boxes)
    times = np.array(times)
    return len(times) / times.sum(), float(np.percentile(times, 95) * 1000), all_boxes


def annotate(frame, boxes, label):
    img = frame.copy()
    for x1, y1, x2, y2, _ in boxes:
        cv2.rectangle(img, (x1, y1), (x2, y2), (0, 255, 0), 2)
    cv2.putText(img, f"{label}: {len(boxes)}", (5, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
    return img


def main():
    fetch()
    OUT.mkdir(exist_ok=True)
    raw = load_frames()
    print(f"{platform.processor() or platform.machine()}, {os.cpu_count()} logical CPUs, "
          f"OpenCV {cv2.__version__}, Python {sys.version.split()[0]}, {len(raw)} frames per run")
    detectors = [Hog(), MobileNetSsd(), Yolo()]
    rows = []
    for w, h in RESOLUTIONS:
        frames = [cv2.resize(f, (w, h)) for f in raw]
        sample = {}
        for det in detectors:
            fps, p95, boxes = run(det, frames)
            rows.append({"detector": det.name, "res": f"{w}x{h}", "mode": "every frame",
                         "fps": round(float(fps), 1), "p95_ms": round(p95, 1)})
            print(rows[-1])
            for i in SAMPLE_FRAMES:
                sample.setdefault(i, []).append(annotate(frames[i], boxes[i], det.name))
            if (w, h) == RESOLUTIONS[0]:
                for mode, kwargs in [(f"every {EVERY_N}rd frame", {"every_n": EVERY_N}),
                                     ("ROI crop (middle half)", {"roi": True})]:
                    fps, p95, _ = run(det, frames, **kwargs)
                    rows.append({"detector": det.name, "res": f"{w}x{h}", "mode": mode,
                                 "fps": round(float(fps), 1), "p95_ms": round(p95, 1)})
                    print(rows[-1])
        for i, imgs in sample.items():
            cv2.imwrite(str(OUT / f"frame{i:03d}_{w}x{h}.jpg"), np.hstack(imgs))
    rh, rw = raw[0].shape[:2]
    for i in SAMPLE_FRAMES:
        crop = raw[i][int(ZOOM[1] * rh):int(ZOOM[3] * rh), int(ZOOM[0] * rw):int(ZOOM[2] * rw)]
        zoomed = cv2.resize(crop, RESOLUTIONS[0])
        imgs = [annotate(zoomed, det.detect(zoomed), det.name) for det in detectors]
        cv2.imwrite(str(OUT / f"frame{i:03d}_zoomed.jpg"), np.hstack(imgs))
    (DATA / "results.json").write_text(json.dumps(rows, indent=2))
    print("\n| Detector | Resolution | Mode | Avg FPS | p95 frame time (ms) |\n|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['detector']} | {r['res']} | {r['mode']} | {r['fps']} | {r['p95_ms']} |")
    print(f"\nAnnotated sample frames in {OUT}")


if __name__ == "__main__":
    main()
