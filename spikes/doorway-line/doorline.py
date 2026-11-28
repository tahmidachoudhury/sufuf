"""Throwaway spike: find the doorway counting line automatically, or calibrate it by hand.

    python doorline.py auto                 # try automatic detection on the sample images
    python doorline.py calibrate SOURCE     # click the line by hand; SOURCE is an image,
                                            # a video file or a camera index such as 0

Calibration writes line.json:
    {"line": [[x1, y1], [x2, y2]], "inside": "left"}
Coordinates are fractions of the frame width and height (0 to 1). "inside" is the side
of the directed line from point 1 to point 2, as seen on screen.
"""

import json
import math
import sys
import time
import urllib.request
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
SHOTS = HERE / "screenshots"
CONFIG = HERE / "line.json"

# Openly licensed doorway photos on Wikimedia Commons (licences in RESULTS.md).
THUMB = "https://upload.wikimedia.org/wikipedia/commons/thumb/"
IMAGES = {
    "hallway": THUMB + "6/6e/Hallway_doors_on_third_floor_of_a_building_at_St._Petersburg_College_Clearwater_Campus%2C_Florida%2C_US%2C_on_19_August_2019.jpg/960px-Hallway_doors_on_third_floor_of_a_building_at_St._Petersburg_College_Clearwater_Campus%2C_Florida%2C_US%2C_on_19_August_2019.jpg",
    "mosque-door": THUMB + "9/96/Kuwait_City_Grand_Mosque_Interior_Amir%27s_Entrance_Area_Door.jpg/960px-Kuwait_City_Grand_Mosque_Interior_Amir%27s_Entrance_Area_Door.jpg",
    "house-front": THUMB + "1/13/Front_Entrance_to_Headmaster%27s_House%2C_Winchester_College.jpg/960px-Front_Entrance_to_Headmaster%27s_House%2C_Winchester_College.jpg",
    "bank-entrance": THUMB + "6/61/Main_entrance_door%2C_U.S._National_Bank_Building%2C_Portland%2C_OR_2025-04-02.jpg/960px-Main_entrance_door%2C_U.S._National_Bank_Building%2C_Portland%2C_OR_2025-04-02.jpg",
    "warehouse-doorway": THUMB + "3/38/Interior_view_of_unoccupied_space%3B_showing_open_doorway_to_adjacent_room%3B_near_center_of_building%3B_view_to_east._-_Ellsworth_Air_Force_Base%2C_Warehouse%2C_789_Twining_Street%2C_Blackhawk%2C_HABS_SD-21-U-5.tif/lossy-page1-960px-thumbnail.tif.jpg",
    "mosque-exterior": THUMB + "7/7c/Doha_Al_Qubaib_Mosque_Exterior_Door_5.jpg/960px-Doha_Al_Qubaib_Mosque_Exterior_Door_5.jpg",
}
WIDTH = 640


# ---------- automatic: Canny + probabilistic Hough ----------

def angle_deg(x1, y1, x2, y2):
    return abs(np.degrees(np.arctan2(y2 - y1, x2 - x1))) % 180


def find_door(img):
    """Return (lines, left, right, lintel). Uprights are (x, y_top, y_bottom), lintel is y or None."""
    h, w = img.shape[:2]
    gray = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    edges = cv2.Canny(gray, 50, 150)
    found = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=60, minLineLength=int(0.1 * h), maxLineGap=10)
    lines = [] if found is None else [tuple(l) for l in found[:, 0]]
    vert = [l for l in lines if abs(angle_deg(*l) - 90) < 8 and abs(l[3] - l[1]) > 0.2 * h]
    horiz = [l for l in lines if min(angle_deg(*l), 180 - angle_deg(*l)) < 8]

    # Merge verticals that sit within 12 px of each other into one upright.
    uprights = []
    for x1, y1, x2, y2 in sorted(vert, key=lambda l: (l[0] + l[2]) / 2):
        x, top, bottom = (x1 + x2) / 2, min(y1, y2), max(y1, y2)
        if uprights and x - uprights[-1][0] < 12:
            ux, ut, ub = uprights[-1]
            uprights[-1] = ((ux + x) / 2, min(ut, top), max(ub, bottom))
        else:
            uprights.append((x, top, bottom))

    # Pick the pair of uprights that best looks like a door: a plausible width,
    # long edges, and a horizontal lintel near their tops.
    best, best_score = (None, None, None), 0
    for i, a in enumerate(uprights):
        for b in uprights[i + 1:]:
            if not 0.15 * w < b[0] - a[0] < 0.9 * w:
                continue
            top = min(a[1], b[1])
            lintel = [l for l in horiz
                      if abs((l[1] + l[3]) / 2 - top) < 0.08 * h
                      and min(l[0], l[2]) < a[0] + 0.25 * (b[0] - a[0])
                      and max(l[0], l[2]) > b[0] - 0.25 * (b[0] - a[0])]
            score = (a[2] - a[1]) + (b[2] - b[1]) + (0.5 * h if lintel else 0)
            if score > best_score:
                lintel_y = int(np.mean([(l[1] + l[3]) / 2 for l in lintel])) if lintel else None
                best, best_score = (a, b, lintel_y), score
    return (lines, *best)


def download(url, path):
    req = urllib.request.Request(url, headers={"User-Agent": "doorway-line-spike/0.1"})
    for wait in (10, 30, 60, 0):  # Commons rate-limits quick bursts, so back off and retry
        try:
            path.write_bytes(urllib.request.urlopen(req).read())
            return
        except urllib.error.HTTPError as e:
            if e.code != 429 or not wait:
                raise
            time.sleep(wait)


def auto():
    DATA.mkdir(exist_ok=True)
    SHOTS.mkdir(exist_ok=True)
    for name, url in IMAGES.items():
        path = DATA / f"{name}.jpg"
        if not path.exists():
            download(url, path)
        img = cv2.imread(str(path))
        img = cv2.resize(img, (WIDTH, int(img.shape[0] * WIDTH / img.shape[1])))
        h, w = img.shape[:2]
        # Same scene under dim light and from a slanted camera angle.
        tilt = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]),
                                           np.float32([[0.12 * w, 0.05 * h], [w, 0], [w, h], [0.08 * w, 0.92 * h]]))
        variants = {"original": img,
                    "dim": cv2.convertScaleAbs(img, alpha=0.35, beta=0),
                    "angled": cv2.warpPerspective(img, tilt, (w, h), borderMode=cv2.BORDER_REPLICATE)}
        panels = []
        for label, v in variants.items():
            lines, left, right, lintel = find_door(v)
            out = v.copy()
            for x1, y1, x2, y2 in lines:
                cv2.line(out, (x1, y1), (x2, y2), (160, 160, 160), 1)
            if left:
                for x, top, bottom in (left, right):
                    cv2.line(out, (int(x), int(top)), (int(x), int(bottom)), (255, 0, 0), 3)
                if lintel is not None:
                    cv2.line(out, (int(left[0]), lintel), (int(right[0]), lintel), (0, 0, 255), 3)
                y = int((max(left[1], right[1]) + min(left[2], right[2])) / 2)
                cv2.line(out, (int(left[0]), y), (int(right[0]), y), (0, 255, 0), 3)
            status = "no door found" if not left else ("door + lintel" if lintel is not None else "uprights only")
            cv2.putText(out, f"{label}: {status}", (8, 36), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 255, 255), 3)
            print(f"{name:16s} {label:9s} {len(lines):4d} lines  {status}")
            panels.append(cv2.resize(out, (240, int(h * 240 / w)), interpolation=cv2.INTER_AREA))
        cv2.imwrite(str(SHOTS / f"{name}.png"), np.hstack(panels), [cv2.IMWRITE_PNG_COMPRESSION, 9])
    print(f"screenshots in {SHOTS}")


# ---------- manual: two clicks plus a click on the inside ----------

def side_of(line, point):
    """Which side of the directed line point lies on, as seen on screen (y points down)."""
    (x1, y1), (x2, y2) = line
    cross = (x2 - x1) * (point[1] - y1) - (y2 - y1) * (point[0] - x1)
    return "right" if cross > 0 else "left"


def make_config(clicks, w, h):
    p1, p2, inside = [(x / w, y / h) for x, y in clicks]
    line = [[round(p1[0], 4), round(p1[1], 4)], [round(p2[0], 4), round(p2[1], 4)]]
    return {"line": line, "inside": side_of(line, inside)}


def first_frame(source):
    if source.isdigit() or Path(source).suffix.lower() not in (".jpg", ".jpeg", ".png"):
        cap = cv2.VideoCapture(int(source) if source.isdigit() else source)
        frame = None
        for _ in range(30 if source.isdigit() or "://" in source else 1):  # let camera exposure settle
            ok, f = cap.read()
            if ok:
                frame = f
        cap.release()
    else:
        frame = cv2.imread(source)
    if frame is None:
        sys.exit(f"could not read a frame from {source}")
    return frame


def calibrate(source):
    frame = first_frame(source)
    h, w = frame.shape[:2]
    clicks = []
    prompts = ["click one end of the counting line", "click the other end", "click anywhere on the INSIDE"]

    def on_click(event, x, y, *_):
        if event == cv2.EVENT_LBUTTONDOWN and len(clicks) < 3:
            clicks.append((x, y))

    cv2.namedWindow("calibrate")
    cv2.setMouseCallback("calibrate", on_click)
    while len(clicks) < 3:
        view = frame.copy()
        for p in clicks:
            cv2.circle(view, p, 5, (0, 255, 0), -1)
        if len(clicks) == 2:
            cv2.line(view, clicks[0], clicks[1], (0, 255, 0), 2)
        cv2.putText(view, prompts[len(clicks)], (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
        cv2.imshow("calibrate", view)
        if cv2.waitKey(20) & 0xFF == 27 or cv2.getWindowProperty("calibrate", cv2.WND_PROP_VISIBLE) < 1:
            sys.exit("cancelled")
    cv2.destroyAllWindows()
    (x1, y1), (x2, y2), (px, py) = clicks
    length = math.hypot(x2 - x1, y2 - y1)
    if length < 10:
        sys.exit("the two line points are too close together, run calibrate again")
    if abs((x2 - x1) * (py - y1) - (y2 - y1) * (px - x1)) / length < 10:
        sys.exit("the inside click is too close to the line, run calibrate again")
    config = make_config(clicks, w, h)
    CONFIG.write_text(json.dumps(config) + "\n")
    print(f"saved {CONFIG}: {config}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["auto"]:
        auto()
    elif sys.argv[1:2] == ["calibrate"] and len(sys.argv) == 3:
        calibrate(sys.argv[2])
    else:
        sys.exit(__doc__)
