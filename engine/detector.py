"""Person detection with YOLOv8n through ultralytics, as chosen in ADR 0001."""
import math
import os
import re

PERSON = 0   # COCO class id


class PersonDetector:
    """Callable that returns (x1, y1, x2, y2, conf) boxes, in frame pixels, for people only.

    `imgsz` is the inference size: ultralytics resizes each frame (or crop) to it, so a smaller
    value is faster but misses smaller people. `roi` is an optional [x1, y1, x2, y2] crop around
    the doorway, as fractions of the frame; boxes are shifted back to full-frame pixels.
    `model` is a weights path, or an already loaded model.
    """

    def __init__(self, model="yolov8n.pt", confidence=0.4, imgsz=640, roi=None, device="cpu"):
        if not 0 < confidence < 1:
            raise ValueError("detector.confidence must be between 0 and 1")
        if roi is not None:
            if (not isinstance(roi, (list, tuple)) or len(roi) != 4
                    or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1
                               for v in roi)
                    or roi[0] >= roi[2] or roi[1] >= roi[3]):
                raise ValueError("detector.roi must be [x1, y1, x2, y2] fractions with x1 < x2 and y1 < y2")
        if isinstance(model, str) and not (os.path.isfile(model) or re.fullmatch(r"[\w.-]+\.pt", model)):
            # ultralytics treats a URL as a remote inference server and would send it every
            # frame (#17). Only a weights file on this device, or the bare name of official
            # weights that ultralytics downloads (yolov8n.pt), is accepted.
            raise ValueError("detector.model must be a weights file on this device, such as yolov8n.pt, not a URL")
        if isinstance(model, str):
            from ultralytics import YOLO   # imported here: loading torch takes a few seconds
            model = YOLO(model)
        elif not hasattr(model, "predict"):
            raise ValueError("detector.model must be a weights path, for example yolov8n.pt")
        self.model = model
        self.confidence = confidence
        self.imgsz = max(32, math.ceil(int(imgsz) / 32) * 32)   # the network needs a multiple of 32
        self.roi = roi
        self.device = device

    @classmethod
    def from_config(cls, settings):
        """Build from the config's detector section. every_n belongs to the frame loop."""
        return cls(**{k: v for k, v in settings.items() if k != "every_n"})

    def __call__(self, frame):
        x0 = y0 = 0
        image = frame
        if self.roi:
            h, w = frame.shape[:2]
            x0, y0 = int(self.roi[0] * w), int(self.roi[1] * h)
            image = frame[y0:int(self.roi[3] * h), x0:int(self.roi[2] * w)]
            if min(image.shape[:2]) < 32:
                raise ValueError(f"detector.roi is too small for a {w}x{h} frame: "
                                 f"the crop is {image.shape[1]}x{image.shape[0]} pixels")
        result = self.model.predict(image, imgsz=self.imgsz, classes=[PERSON], conf=self.confidence,
                                    device=self.device, verbose=False)[0]
        boxes = []
        for box in result.boxes:
            x1, y1, x2, y2 = box.xyxy[0].tolist()
            boxes.append((x1 + x0, y1 + y0, x2 + x0, y2 + y0, float(box.conf)))
        return boxes
