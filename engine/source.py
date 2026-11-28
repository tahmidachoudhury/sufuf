"""Video input from a webcam, a file or a stream URL, with reconnect on live sources."""
import logging
import os
from urllib.parse import urlsplit
import time

import cv2

log = logging.getLogger(__name__)

MIN_BACKOFF = 0.5
MAX_BACKOFF = 10.0


def describe(source):
    """The source for logs and errors. A stream URL is cut down to its scheme, host and port:
    cameras put passwords in the user:password@ part, the query (?pwd=) and even the path
    (/user=admin_password=...), so none of those is ever shown."""
    if not isinstance(source, str) or "://" not in source:
        return source
    scheme, rest = source.split("://", 1)
    try:
        parts = urlsplit(source)
        host, port = parts.hostname, parts.port
    except ValueError:
        host = port = None
    # Any "@" other than the one ending the credentials means a password with an unencoded
    # "/" or "@" in it, which moves the host (rtsp://admin:12/34@cam): then show nothing.
    if not host or ("@" in rest and (rest.count("@") > 1 or "@" not in parts.netloc)):
        return f"{scheme}://***"
    return f"{scheme}://{host}{f':{port}' if port else ''}/***"


class VideoSource:
    def __init__(self, source):
        self.source = source
        # A file that ends is finished. Anything else (webcam index, stream URL, /dev/video0)
        # is live: if it stops after working, it has dropped, so reconnect.
        self.is_file = isinstance(source, str) and os.path.isfile(source)
        self.cap = None
        self.backoff = MIN_BACKOFF
        self.ever_opened = False
        self.frames_read = 0

    @property
    def fps(self):
        fps = self.cap.get(cv2.CAP_PROP_FPS) if self.cap else 0
        return fps if fps and fps > 0 else 30.0

    def frames(self):
        """Yield frames until a file ends. Live sources reconnect forever."""
        try:
            while True:
                if self.cap is None and not self._open():
                    # A source that never worked is a config mistake (wrong index, bad URL,
                    # misspelt path), so fail loudly instead of retrying forever.
                    if self.is_file or not self.ever_opened:
                        raise RuntimeError(f"could not open video source: {describe(self.source)!r}")
                    self._wait()
                    continue
                ok, frame = self.cap.read()
                if ok:
                    self.backoff = MIN_BACKOFF
                    self.frames_read += 1
                    yield frame
                    continue
                if self.is_file:
                    if self.frames_read == 0:
                        raise RuntimeError(f"could not decode any frames from {describe(self.source)!r}")
                    return
                log.warning("lost video source %r, reconnecting", describe(self.source))
                self.release()
                self._wait()
        finally:
            self.release()

    def release(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def _open(self):
        # Open stream URLs with FFmpeg only: when it fails, OpenCV's other backends print the
        # full URL, password included, on the console.
        is_url = isinstance(self.source, str) and "://" in self.source
        cap = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG) if is_url else cv2.VideoCapture(self.source)
        if not cap.isOpened():
            cap.release()
            log.warning("could not open video source %r", describe(self.source))
            return False
        self.cap = cap
        self.ever_opened = True
        log.info("opened video source %r", describe(self.source))
        return True

    def _wait(self):
        log.info("retrying in %.1fs", self.backoff)
        time.sleep(self.backoff)
        self.backoff = min(self.backoff * 2, MAX_BACKOFF)
