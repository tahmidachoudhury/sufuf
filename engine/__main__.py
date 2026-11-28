"""Run the engine: python -m engine --config engine/config.yaml [--debug [--raw] | --calibrate]"""
import argparse
import dataclasses
import itertools
import logging
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import cv2

from engine import config as config_mod
from engine.counter import LineCounter
from engine.overlay import draw
from engine.source import LatestFrame, VideoSource, describe
from engine.tracker import CentroidTracker

log = logging.getLogger("engine")
# The tracker and counter settings are in pixels and were tuned at 640 wide. On a wider frame
# the detector still sees every pixel (its roi and imgsz work as set), but its boxes are scaled
# to 640 wide before tracking and counting: otherwise a 1080p phone moves people 3 times as
# many pixels per frame, past max_distance, and nothing is counted.
WORK_WIDTH = 640


def scale_boxes(detections, factor):
    return [(x1 * factor, y1 * factor, x2 * factor, y2 * factor, *rest)
            for x1, y1, x2, y2, *rest in detections]
WINDOW = "Sufuf engine (q to quit)"


@dataclass
class RunResult:
    frames: int
    counts: dict


def no_detector(_frame):
    """Sees nobody. For tests and for checking a video source without loading the model."""
    return []


def load_detector(settings):
    try:
        from engine.detector import PersonDetector
        return PersonDetector.from_config(settings)
    except ImportError as e:
        raise RuntimeError(f"{e}. Install the engine's packages: pip install -r engine/requirements.txt") from e


def frame_step(settings):
    every_n = settings.get("every_n", 1)
    if not isinstance(every_n, int) or isinstance(every_n, bool) or every_n < 1:
        raise ValueError("detector.every_n must be a whole number, 1 or more")
    return every_n


def run(cfg, debug=False, detect=None, on_event=None, raw=False):
    """Process frames until the source ends or the operator quits.

    `detect(frame)` returns (x1, y1, x2, y2, conf) boxes; by default it is the YOLOv8n person
    detector built from the config. `on_event` receives each CrossingEvent, which is where the
    API client (#15) hooks in. The debug window shows a private view that can be projected
    (silhouettes only, #17); `raw` shows the camera image itself.
    """
    every_n = frame_step(cfg.detector)
    if detect is None:
        detect = load_detector(cfg.detector)
    source = VideoSource(cfg.source)
    live = None if source.is_file else LatestFrame(source)
    tracker = CentroidTracker(**cfg.tracker)
    counter = None
    frame_size = None
    reconnects = 0
    detections, tracks = [], []

    frames, fps, window_start, window_frames = 0, 0.0, time.monotonic(), 0
    try:
        for frame in (live.frames() if live else source.frames()):
            frame_start = time.monotonic()
            frames += 1

            original = frame
            h, w = frame.shape[:2]
            scale = 1.0
            if w > WORK_WIDTH:
                scale = WORK_WIDTH / w
                h, w = round(h * scale), WORK_WIDTH
                frame = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)   # for the window
            generation = live.generation if live else source.reconnects
            if counter is None:
                # The first frame sets the connection we start on, even if the stream had
                # already dropped and come back before it.
                reconnects = generation
            elif generation != reconnects:
                # This frame was read after the stream dropped and came back: nobody's position
                # from before the gap can be trusted, so start tracking afresh. Counts are kept.
                log.info("video source reconnected, resetting tracks")
                reconnects = generation
                tracker = CentroidTracker(**cfg.tracker)
                detections, tracks = [], []
                counter.prune([])
            if (w, h) != frame_size:
                line = cfg.counting_line.to_pixels(w, h)
                if counter is None:
                    counter = LineCounter(line, cfg.counting_line.inside, on_event=on_event, **cfg.counting)
                else:
                    # The stream came back at another resolution: old positions no longer line up,
                    # so start tracking afresh. Counts so far are kept.
                    log.info("resolution changed to %dx%d, resetting tracks", w, h)
                    tracker = CentroidTracker(**cfg.tracker)
                    detections, tracks = [], []
                    counter.prune([])
                    counter.line = line
                frame_size = (w, h)

            # With every_n > 1, skipped frames are only displayed: the tracker and counter see
            # the detected frames as consecutive, so their frame settings count detected frames.
            if (frames - 1) % every_n == 0:
                detections = detect(original)
                if scale != 1.0:
                    detections = scale_boxes(detections, scale)
                tracks = tracker.update(detections)
                counter.prune(tracker.tracks.keys())
                for event in counter.update([(t.id, t.centre) for t in tracks],
                                            datetime.now(timezone.utc)):
                    log.info("crossing %s (in %d, out %d)", event.direction,
                             counter.counts["in"], counter.counts["out"])

            window_frames += 1
            now = time.monotonic()
            if now - window_start >= 1.0:
                fps = window_frames / (now - window_start)
                window_start, window_frames = now, 0
                if debug:
                    log.debug("%.1f fps", fps)

            if debug:
                cv2.imshow(WINDOW, draw(frame, cfg.counting_line, detections, tracks, counter.counts, fps,
                                         private=not raw))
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
        if live:
            live.close()
        else:
            source.release()
        if debug:
            cv2.destroyAllWindows()
    counts = dict(counter.counts) if counter else {"in": 0, "out": 0}
    log.info("processed %d frames: in %d, out %d", frames, counts["in"], counts["out"])
    return RunResult(frames, counts)


def grab_frame(source_setting, warmup=10):
    """One frame to calibrate on. A webcam's first frames are often dark, so skip a few."""
    source = VideoSource(source_setting)
    frame = None
    for i, frame in enumerate(source.frames()):
        if source.is_file or i >= warmup:
            break
    source.release()
    if frame is None:
        raise RuntimeError(f"no frame from video source {describe(source_setting)!r}")
    return frame


def calibrate(config_path):
    """Let the operator draw the counting line on a live frame and save it to config.yaml."""
    from engine.calibration import calibrate_frame

    log.warning("calibration shows the camera image: keep this window on your own screen")
    line = calibrate_frame(grab_frame(config_mod.load_source(config_path)))
    if line is None:
        log.info("calibration cancelled; %s unchanged", config_path)
        return
    config_mod.save_counting_line(config_path, line.to_config())
    log.info("saved counting line %s (inside: %s) to %s", line.to_config()["line"], line.inside.value, config_path)


def make_sender(cfg):
    """The API client for crossing events (#15), or None when the API is not configured."""
    from engine.event_sender import EventSender, EventSenderConfig

    if not (os.environ.get("SUFUF_API_URL") or cfg.api_url):
        log.warning("api.url is not set: crossings are counted but not sent")
        return None
    if not cfg.api_key:
        log.warning("SUFUF_API_KEY is not set: crossings are counted but not sent")
        return None
    sender_cfg = EventSenderConfig.with_environment_overrides(
        api_url=cfg.api_url, api_key=cfg.api_key, masjid_id=cfg.masjid_id, camera_id=cfg.camera_id)
    base = sender_cfg.api_url.rstrip("/")
    if base.endswith("/api/v1"):
        # The sender adds /api/v1 itself; an older config that includes it would post to
        # /api/v1/api/v1/... and every batch would come back 404.
        log.warning("api.url should not end in /api/v1; using %s", base[:-len("/api/v1")])
        sender_cfg = dataclasses.replace(sender_cfg, api_url=base[:-len("/api/v1")])
    log.info("sending crossings to %s for masjid %s", sender_cfg.api_url, cfg.masjid_id)
    return EventSender(sender_cfg)


def event_ids():
    """event_id values for the API: a session id drawn at start-up, then a sequence number, so a
    resent batch is recognised as a duplicate and a restart never reuses an id."""
    session = uuid.uuid4().hex[:8]
    return (f"{session}-{n:06d}" for n in itertools.count(1))


def run_and_send(cfg, debug=False, flush_timeout=10.0, raw=False):
    sender = make_sender(cfg)
    if sender is None:
        return run(cfg, debug=debug, raw=raw)
    ids = event_ids()

    def send(event):
        # The id says nothing about the person: no track number leaves the engine (#17).
        sender.enqueue(event.direction, event.timestamp, event_id=next(ids))

    try:
        return run(cfg, debug=debug, on_event=send, raw=raw)
    finally:
        try:
            sender.close(timeout=flush_timeout)
        except TimeoutError:
            log.error("%d crossing(s) could not be delivered before exit", sender.pending_count)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m engine", description=__doc__)
    parser.add_argument("--config", default="engine/config.yaml", help="path to config.yaml")
    parser.add_argument("--debug", action="store_true",
                        help="show a local window with the line, tracks and counts, and each person as a "
                             "silhouette: nothing from the camera, so it can be projected")
    parser.add_argument("--raw", action="store_true",
                        help="with --debug, show the camera image itself, for setting up on your own "
                             "screen: never project it")
    parser.add_argument("--calibrate", action="store_true",
                        help="draw the counting line on a frame from the source and save it to the config")
    args = parser.parse_args(argv)
    if args.raw and not args.debug:
        parser.error("--raw only changes the --debug window")
    if args.calibrate and args.debug:
        parser.error("--calibrate opens its own window: run it without --debug")

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        if args.calibrate:
            calibrate(args.config)
        else:
            if args.raw:
                log.warning("--raw shows faces: keep this window on your own screen, never project it")
            run_and_send(config_mod.load(args.config), debug=args.debug, raw=args.raw)
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (RuntimeError, ValueError, TypeError, OSError, cv2.error) as e:
        # cv2.error: for example no display for the --debug or --calibrate window.
        log.error("%s", e)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
