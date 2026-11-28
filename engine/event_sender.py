"""Background delivery of doorway crossing events to the Sufuf API."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import http.client
import ipaddress
import json
import logging
import math
import os
import threading
import time
from types import TracebackType
from typing import Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen


LOGGER = logging.getLogger(__name__)


class EventDeliveryError(RuntimeError):
    """Raised internally when an event batch cannot be delivered."""


class EventRejectedError(EventDeliveryError):
    """The API refused the batch as malformed. Sending it again would fail the same way."""


# Responses that mean the batch itself is wrong: dropped, as the API contract says. Other 4xx
# are kept and retried, because they come from setup that gets fixed while the engine runs:
# 401/403 a wrong key, 404 a masjid not registered yet, 408/429 timing.
_MALFORMED_REQUEST = {400, 413, 422}
# The API's limits (docs/api.md): events per request, and the length of camera_id.
MAX_BATCH_SIZE = 500
MAX_CAMERA_ID = 64
# Once the engine is exiting, retry this often rather than sit out the full backoff.
CLOSING_RETRY = 0.5


def _is_loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


@dataclass(frozen=True, slots=True)
class EventSenderConfig:
    """Connection and batching settings for :class:`EventSender`."""

    api_url: str
    api_key: str
    masjid_id: str
    camera_id: str
    batch_size: int = 10
    flush_interval: float = 1.0
    request_timeout: float = 5.0
    initial_backoff: float = 1.0
    max_backoff: float = 10.0

    def __post_init__(self) -> None:
        parsed_url = urlsplit(self.api_url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise ValueError("api_url must be an absolute HTTP or HTTPS URL")
        if "?" in self.api_url or "#" in self.api_url:
            raise ValueError("api_url must not include a query or fragment")
        if not self.api_key:
            raise ValueError("api_key must not be empty")
        # A key pasted with a line break would make every request fail inside urllib.
        # It travels in an HTTP header, so plain printable ASCII only.
        if self.api_key != self.api_key.strip() or not (self.api_key.isascii() and self.api_key.isprintable()):
            raise ValueError("the camera key has spaces, a line break or a curly quote in it: copy it again")
        if not self.masjid_id:
            raise ValueError("masjid_id must not be empty")
        # The API answers 400 to a longer camera_id, and every batch would be dropped.
        if not 1 <= len(self.camera_id) <= MAX_CAMERA_ID:
            raise ValueError(f"camera_id must be 1 to {MAX_CAMERA_ID} characters, as the API requires")
        if (
            not isinstance(self.batch_size, int)
            or isinstance(self.batch_size, bool)
            or not math.isfinite(self.batch_size)
            or not 1 <= self.batch_size <= MAX_BATCH_SIZE
        ):
            raise ValueError(f"batch_size must be a whole number from 1 to {MAX_BATCH_SIZE}")
        if parsed_url.scheme == "http" and not _is_loopback(parsed_url.hostname):
            LOGGER.warning("api_url is plain http to another machine, so the camera key and the "
                           "crossings travel unencrypted: use the tunnel's https address")
        _require_finite_positive("flush_interval", self.flush_interval)
        _require_finite_positive("request_timeout", self.request_timeout)
        _require_finite_positive("initial_backoff", self.initial_backoff)
        _require_finite_positive("max_backoff", self.max_backoff)
        if self.max_backoff < self.initial_backoff:
            raise ValueError("max_backoff must be at least initial_backoff")

    @classmethod
    def with_environment_overrides(
        cls,
        *,
        api_url: str,
        api_key: str,
        masjid_id: str,
        camera_id: str,
        environment: Mapping[str, str] | None = None,
        batch_size: int = 10,
        flush_interval: float = 1.0,
        request_timeout: float = 5.0,
        initial_backoff: float = 1.0,
        max_backoff: float = 10.0,
    ) -> EventSenderConfig:
        """Build config, allowing deployment secrets to override file values."""

        values = os.environ if environment is None else environment
        return cls(
            # An exported but empty variable counts as unset.
            api_url=values.get("SUFUF_API_URL") or api_url,
            api_key=values.get("SUFUF_API_KEY") or api_key,
            masjid_id=masjid_id,
            camera_id=camera_id,
            batch_size=batch_size,
            flush_interval=flush_interval,
            request_timeout=request_timeout,
            initial_backoff=initial_backoff,
            max_backoff=max_backoff,
        )


@dataclass(frozen=True, slots=True)
class _PendingEvent:
    direction: str
    timestamp: str
    enqueued_at: float
    event_id: str | None = None

    def as_payload(self) -> dict[str, str]:
        payload = {"direction": self.direction, "timestamp": self.timestamp}
        if self.event_id:
            payload["event_id"] = self.event_id
        return payload


class EventSender:
    """Queue and deliver crossing events without network work in the frame loop."""

    def __init__(self, config: EventSenderConfig) -> None:
        self._config = config
        self._pending: deque[_PendingEvent] = deque()
        self._condition = threading.Condition()
        self._closing = False
        self._worker = threading.Thread(
            target=self._run,
            name="sufuf-event-sender",
            daemon=True,
        )
        self._worker.start()

    def enqueue(
        self,
        direction: str,
        timestamp: datetime | str,
        event_id: str | None = None,
    ) -> None:
        """Add a captured crossing event and return without doing network I/O.

        ``event_id`` lets the API recognise a resent crossing as a duplicate. It must be unique
        for this camera for good, so it should start with an id drawn when the engine starts.
        """

        if direction not in {"in", "out"}:
            raise ValueError("direction must be 'in' or 'out'")
        if event_id is not None and (not isinstance(event_id, str) or not event_id):
            raise ValueError("event_id must be a non-empty string")

        event = _PendingEvent(
            direction=direction,
            timestamp=_format_timestamp(timestamp),
            enqueued_at=time.monotonic(),
            event_id=event_id,
        )
        with self._condition:
            if self._closing:
                raise RuntimeError("event sender is closing")
            self._pending.append(event)
            self._condition.notify_all()

    @property
    def pending_count(self) -> int:
        """Return the number of events waiting for successful delivery."""

        with self._condition:
            return len(self._pending)

    def wait_until_empty(self, timeout: float | None = None) -> bool:
        """Wait until every queued event has received a successful response."""

        deadline = None if timeout is None else time.monotonic() + timeout
        with self._condition:
            while self._pending:
                if deadline is None:
                    self._condition.wait()
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(timeout=remaining)
            return True

    def close(self, timeout: float | None = None) -> None:
        """Flush queued events and stop the worker.

        If the API remains unavailable beyond ``timeout``, the worker keeps the
        events queued and continues retrying. A later call can wait again.
        """

        with self._condition:
            self._closing = True
            self._condition.notify_all()
        self._worker.join(timeout=timeout)
        if self._worker.is_alive():
            raise TimeoutError("event sender still has undelivered events")

    def __enter__(self) -> EventSender:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _run(self) -> None:
        backoff = self._config.initial_backoff
        while True:
            batch = self._next_batch()
            if batch is None:
                return

            try:
                self._send_batch(batch)
            except EventRejectedError as error:
                # A malformed batch is not retried, as the API contract says: drop it so it
                # cannot block every event queued behind it, and leave the details in the log.
                LOGGER.error(
                    "API rejected %d crossing event(s), dropping them: %s",
                    len(batch),
                    error,
                )
            except Exception as error:  # noqa: BLE001 - a dead worker would strand the queue
                if isinstance(error, EventDeliveryError):
                    LOGGER.warning("Unable to send crossing events: %s", error)
                else:
                    LOGGER.exception("Unexpected error while sending crossing events, retrying")
                self._sit_out(backoff)
                backoff = min(backoff * 2, self._config.max_backoff)
                continue

            with self._condition:
                for _ in batch:
                    self._pending.popleft()
                self._condition.notify_all()
            backoff = self._config.initial_backoff

    def _sit_out(self, backoff: float) -> None:
        """Wait the whole backoff: new events notify the condition, so a plain wait would retry
        on every crossing. close() ends the wait so the queue gets one more try straight away,
        then retries every CLOSING_RETRY seconds until close() gives up, rather than in a loop."""
        with self._condition:
            was_closing = self._closing
            deadline = time.monotonic() + (CLOSING_RETRY if was_closing else backoff)
            while (remaining := deadline - time.monotonic()) > 0:
                if self._closing and not was_closing:
                    return
                self._condition.wait(timeout=remaining)

    def _next_batch(self) -> tuple[_PendingEvent, ...] | None:
        with self._condition:
            while True:
                if not self._pending:
                    if self._closing:
                        return None
                    self._condition.wait()
                    continue

                flush_at = self._pending[0].enqueued_at + self._config.flush_interval
                remaining = flush_at - time.monotonic()
                if (
                    self._closing
                    or len(self._pending) >= self._config.batch_size
                    or remaining <= 0
                ):
                    count = min(len(self._pending), self._config.batch_size)
                    return tuple(list(self._pending)[:count])

                self._condition.wait(timeout=remaining)

    def _send_batch(self, batch: tuple[_PendingEvent, ...]) -> None:
        endpoint = (
            self._config.api_url.rstrip("/")
            + "/api/v1/masjids/"
            + quote(self._config.masjid_id, safe="")
            + "/events"
        )
        body = json.dumps(
            {
                "camera_id": self._config.camera_id,
                "events": [event.as_payload() for event in batch],
            },
            separators=(",", ":"),
        ).encode("utf-8")
        request = Request(
            endpoint,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-API-Key": self._config.api_key,
            },
        )

        try:
            with urlopen(request, timeout=self._config.request_timeout) as response:
                status = response.status
                answer = response.read()
        except HTTPError as error:
            detail = error.read()[:300].decode("utf-8", "replace")
            error.close()
            if error.code in _MALFORMED_REQUEST:
                raise EventRejectedError(f"{error} {detail}") from error
            if error.code in (401, 403, 404):
                LOGGER.error("API refused crossing events, check the camera key and masjid id: %s %s",
                             error, detail)
            raise EventDeliveryError(str(error)) from error
        except (URLError, TimeoutError, OSError, http.client.HTTPException) as error:
            raise EventDeliveryError(str(error)) from error

        if not 200 <= status < 300:
            raise EventDeliveryError(f"API returned HTTP {status}")
        _check_receipt(answer, len(batch), self._config.masjid_id)


def _check_receipt(answer: bytes, sent: int, masjid_id: str) -> None:
    """Only the API's own receipt shows the events arrived: its three counts and the masjid
    they were counted for (docs/api.md). A 200 from something else, such as a Wi-Fi login page
    or a wrong address behind a proxy, must not empty the queue."""
    try:
        receipt = json.loads(answer)
        accepted, duplicates = receipt["accepted"], receipt["duplicates"]
        before_reset, counted_for = receipt["before_reset"], receipt["masjid_id"]
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise EventDeliveryError("the answer did not come from the Sufuf API: check api.url") from error
    counts = (accepted, duplicates, before_reset)
    # Whole numbers only: json gives True for true, and int(True) would be 1.
    if not all(type(n) is int and n >= 0 for n in counts) or before_reset > accepted:
        raise EventDeliveryError("the answer did not come from the Sufuf API: check api.url")
    if counted_for != masjid_id:
        raise EventDeliveryError(f"the API counted the events for {counted_for!r}, not {masjid_id!r}")
    if accepted + duplicates != sent:
        raise EventDeliveryError(f"the API acknowledged {accepted + duplicates} of {sent} crossing events")
    if before_reset:
        # Kept by the API but not counted: usually this computer's clock is behind.
        LOGGER.warning("%d crossing event(s) were stamped before the masjid's last reset and were "
                       "not counted: check this computer's clock", before_reset)


def _format_timestamp(timestamp: datetime | str) -> str:
    if isinstance(timestamp, str):
        if not timestamp:
            raise ValueError("timestamp must not be empty")
        iso_timestamp = timestamp[:-1] + "+00:00" if timestamp.endswith("Z") else timestamp
        try:
            timestamp = datetime.fromisoformat(iso_timestamp)
        except ValueError as error:
            raise ValueError("timestamp must be a timezone-aware ISO 8601 value") from error
    if not isinstance(timestamp, datetime):
        raise ValueError("timestamp must be a datetime or ISO 8601 string")
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _require_finite_positive(name: str, value: float) -> None:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be a finite positive number")
