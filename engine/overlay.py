"""Debug overlay: the counting line, detections, running counts and FPS drawn on a frame."""
import cv2

LINE_COLOUR = (0, 255, 255)
BOX_COLOUR = (0, 200, 0)
TEXT_COLOUR = (255, 255, 255)


def draw(frame, counting_line, detections, counts, fps):
    """Draw in place. Detections are (x1, y1, x2, y2, confidence) boxes in pixels."""
    h, w = frame.shape[:2]
    p1, p2 = counting_line.to_pixels(w, h)
    cv2.line(frame, p1, p2, LINE_COLOUR, 2)
    # Keep the label below the status bar.
    cv2.putText(frame, f"inside: {counting_line.inside}", (p1[0], max(p1[1] - 8, 42)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, LINE_COLOUR, 1)

    for x1, y1, x2, y2, conf, *_ in detections:
        cv2.rectangle(frame, (int(x1), int(y1)), (int(x2), int(y2)), BOX_COLOUR, 2)
        cv2.putText(frame, f"{conf:.2f}", (int(x1), int(y1) - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, BOX_COLOUR, 1)

    status = f"in {counts['in']}  out {counts['out']}  net {counts['in'] - counts['out']}  {fps:.0f} fps"
    cv2.rectangle(frame, (0, 0), (w, 26), (0, 0, 0), -1)
    cv2.putText(frame, status, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, TEXT_COLOUR, 1)
    return frame
