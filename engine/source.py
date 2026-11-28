"""Video input from a webcam, a file or a stream URL, with reconnect on live sources."""
import logging
import os
import threading
import time
from urllib.parse import urlsplit

import cv2

log = logging.getLogger(__name__)

MIN_BACKOFF = 0.5
MAX_BACKOFF = 10.0
# A stream that stops sending (phone out of Wi-Fi) must fail its read, so the reconnect below
# runs, instead of hanging on FFmpeg's default of about 30 seconds.
STREAM_TIMEOUTS_MS = [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000]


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
        self.reconnects = 0   # times a live source came back after dropping
        self.stopped = False  # set from another thread to end frames() between reads

    @property
    def fps(self):
        fps = self.cap.get(cv2.CAP_PROP_FPS) if self.cap else 0
        return fps if fps and fps > 0 else 30.0

    def frames(self):
        """Yield frames until a file ends. Live sources reconnect forever."""
        try:
            while not self.stopped:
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
        if is_url:
            cap = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG, STREAM_TIMEOUTS_MS)
        else:
            cap = cv2.VideoCapture(self.source)
        if not cap.isOpened():
            cap.release()
            log.warning("could not open video source %r", describe(self.source))
            return False
        self.cap = cap
        if self.ever_opened:
            self.reconnects += 1
        self.ever_opened = True
        log.info("opened video source %r", describe(self.source))
        return True

    def _wait(self):
        log.info("retrying in %.1fs", self.backoff)
        time.sleep(self.backoff)
        self.backoff = min(self.backoff * 2, MAX_BACKOFF)


class LatestFrame:
    """Live sources only: a thread reads frames as fast as the source sends them and keeps the
    newest, so a frame loop slower than the camera skips old frames instead of falling further
    and further behind (a phone at 30 fps and a laptop at 19 fps would be seconds late within
    a minute). Files are read in full instead, since every frame counts there.
    """

    def __init__(self, source):
        self.source = source
        self.dropped = 0
        # How many times the source had reconnected when the last frame handed out was read,
        # so the frame loop knows exactly which frames come after a gap.
        self.generation = 0
        self._frame = None
        self._error = None
        self._done = False
        self._stop = False
        self._condition = threading.Condition()
        self._thread = threading.Thread(target=self._read, name="sufuf-video", daemon=True)

    def start(self):
        if not self._thread.is_alive() and not self._done:
            self._thread.start()

    def _read(self):
        try:
            for frame in self.source.frames():
                with self._condition:
                    if self._stop:
                        return
                    if self._frame is not None:
                        self.dropped += 1
                    self._frame = (frame, self.source.reconnects)
                    self._condition.notify_all()
        except Exception as error:  # noqa: BLE001 - handed to the frame loop, which raises it
            with self._condition:
                self._error = error
        finally:
            with self._condition:
                self._done = True
                self._condition.notify_all()

    def frames(self):
        self.start()
        try:
            while True:
                with self._condition:
                    while self._frame is None and not self._done:
                        # A timeout, so Ctrl+C still gets through on Windows while the phone is
                        # off the network and no frame comes.
                        self._condition.wait(timeout=0.5)
                    if self._frame is None:
                        if self._error is not None:
                            raise self._error
                        return
                    (frame, self.generation), self._frame = self._frame, None
                yield frame
        finally:
            self.close()

    def close(self, timeout=2.0):
        """Stop reading. The reader releases the camera itself once its current read returns."""
        with self._condition:
            self._stop = True
            self._condition.notify_all()
        # Also ends the source's own retry loop if the camera is still offline.
        self.source.stopped = True
        if self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=timeout)
