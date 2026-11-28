"""Debug overlay: the counting line, detections, tracks, running counts and FPS drawn on a frame."""
import cv2
import numpy as np

LINE_COLOUR = (0, 255, 255)
BOX_COLOUR = (0, 200, 0)
TRACK_COLOUR = (255, 128, 0)
TEXT_COLOUR = (255, 255, 255)
# The private view: a plain background and each detected person as a solid shape.
BACKGROUND = (40, 32, 24)
SILHOUETTE_COLOUR = (90, 170, 90)


def draw(frame, counting_line, detections, tracks, counts, fps, private=True):
    """Draw in place. Detections are (x1, y1, x2, y2, confidence) boxes in pixels; tracks are
    tracker.Track objects, drawn as their ID and a trail of recent positions.

    With `private` (the default) nothing from the camera is kept: the frame is painted over
    with a plain background and each detected person becomes a solid silhouette, so the view
    can be shown to an audience (#17). Without it the camera image is shown as it is, for
    setting up on your own screen only.
    """
    h, w = frame.shape[:2]
    if private:
        frame[:] = BACKGROUND
        for x1, y1, x2, y2, *_ in detections:
            cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), SILHOUETTE_COLOUR, -1)

    p1, p2 = counting_line.to_pixels(w, h)
    cv2.line(frame, p1, p2, LINE_COLOUR, 2)
    # Keep the label below the status bar.
    cv2.putText(frame, f"inside: {counting_line.inside}", (p1[0], max(p1[1] - 8, 42)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, LINE_COLOUR, 1)

    for x1, y1, x2, y2, conf, *_ in detections:
        cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), BOX_COLOUR, 2)
        cv2.putText(frame, f"{conf:.2f}", (int(x1), int(y1) - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, BOX_COLOUR, 1)

    for track in tracks:
        trail = np.array(track.history, np.int32).reshape(-1, 1, 2)
        cv2.polylines(frame, [trail], False, TRACK_COLOUR, 2)
        cx, cy = int(track.centre[0]), int(track.centre[1])
        cv2.circle(frame, (cx, cy), 4, TRACK_COLOUR, -1)
        cv2.putText(frame, f"#{track.id}", (cx + 6, cy - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, TRACK_COLOUR, 1)

    status = f"in {counts['in']}  out {counts['out']}  net {counts['in'] - counts['out']}  {fps:.0f} fps"
    cv2.rectangle(frame, (0, 0), (w, 26), (0, 0, 0), -1)
    cv2.putText(frame, status, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, TEXT_COLOUR, 1)
    return frame
