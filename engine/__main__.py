"""Run the engine: python -m engine --config engine/config.yaml [--debug]"""
import argparse
import logging
import time

import cv2

from engine import config as config_mod
from engine.overlay import draw
from engine.source import VideoSource
from engine.tracker import CentroidTracker

log = logging.getLogger("engine")
WINDOW = "Sufuf engine (q to quit)"


def no_detector(_frame):
    # Person detection (#11) replaces this.
    return []


def run(cfg, debug=False, detect=no_detector):
    """Process frames until the source ends or the operator quits. Returns the frame count.

    `detect(frame)` returns (x1, y1, x2, y2, conf) boxes.
    """
    source = VideoSource(cfg.source)
    tracker = CentroidTracker(**cfg.tracker)
    # Crossing counts (#14) slot in here.
    counts = {"in": 0, "out": 0}
    frame_size = None

    frames, fps, window_start, window_frames = 0, 0.0, time.monotonic(), 0
    try:
        for frame in source.frames():
            frame_start = time.monotonic()
            frames += 1

            h, w = frame.shape[:2]
            if frame_size is not None and (w, h) != frame_size:
                # The stream came back at another resolution: old positions no longer line up,
                # so start tracking afresh.
                log.info("resolution changed to %dx%d, resetting tracks", w, h)
                tracker = CentroidTracker(**cfg.tracker)
            frame_size = (w, h)

            detections = detect(frame)
            tracks = tracker.update(detections)

            window_frames += 1
            now = time.monotonic()
            if now - window_start >= 1.0:
                fps = window_frames / (now - window_start)
                window_start, window_frames = now, 0
                if debug:
                    log.debug("%.1f fps", fps)

            if debug:
                cv2.imshow(WINDOW, draw(frame, cfg.counting_line, detections, tracks, counts, fps))
                # Play files at their own speed so the overlay is watchable; live feeds as fast as they come.
                delay = 1
                if source.is_file:
                    spent_ms = (time.monotonic() - frame_start) * 1000
                    delay = max(1, int(1000 / source.fps - spent_ms))
                if cv2.waitKey(delay) & 0xFF in (ord("q"), 27):
                    break
    except KeyboardInterrupt:
        pass
    finally:
        source.release()
        if debug:
            cv2.destroyAllWindows()
    log.info("processed %d frames", frames)
    return frames


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m engine", description=__doc__)
    parser.add_argument("--config", default="engine/config.yaml", help="path to config.yaml")
    parser.add_argument("--debug", action="store_true",
                        help="show a local window with the frame, detections, tracks, line and counts")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        run(config_mod.load(args.config), debug=args.debug)
    except (RuntimeError, ValueError, TypeError, OSError) as e:
        log.error("%s", e)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
