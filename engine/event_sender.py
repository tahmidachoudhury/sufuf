"""Background delivery of doorway crossing events to the Sufuf API."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import http.client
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
    max_backoff: float = 30.0

    def __post_init__(self) -> None:
        parsed_url = urlsplit(self.api_url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise ValueError("api_url must be an absolute HTTP or HTTPS URL")
        if "?" in self.api_url or "#" in self.api_url:
            raise ValueError("api_url must not include a query or fragment")
        if not self.api_key:
            raise ValueError("api_key must not be empty")
        if not self.masjid_id:
            raise ValueError("masjid_id must not be empty")
        if not self.camera_id:
            raise ValueError("camera_id must not be empty")
        if (
            not isinstance(self.batch_size, int)
            or isinstance(self.batch_size, bool)
            or not math.isfinite(self.batch_size)
            or self.batch_size < 1
        ):
            raise ValueError("batch_size must be at least 1")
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
        max_backoff: float = 30.0,
    ) -> EventSenderConfig:
        """Build config, allowing deployment secrets to override file values."""

        values = os.environ if environment is None else environment
        return cls(
            api_url=values.get("SUFUF_API_URL", api_url),
            api_key=values.get("SUFUF_API_KEY", api_key),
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

    def as_payload(self) -> dict[str, str]:
        return {"direction": self.direction, "timestamp": self.timestamp}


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

    def enqueue(self, direction: str, timestamp: datetime | str) -> None:
        """Add a captured crossing event and return without doing network I/O."""

        if direction not in {"in", "out"}:
            raise ValueError("direction must be 'in' or 'out'")

        event = _PendingEvent(
            direction=direction,
            timestamp=_format_timestamp(timestamp),
            enqueued_at=time.monotonic(),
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
            except EventDeliveryError as error:
                LOGGER.warning("Unable to send crossing events: %s", error)
                with self._condition:
                    self._condition.wait(timeout=backoff)
                backoff = min(backoff * 2, self._config.max_backoff)
                continue

            with self._condition:
                for _ in batch:
                    self._pending.popleft()
                self._condition.notify_all()
            backoff = self._config.initial_backoff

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
                response.read()
        except HTTPError as error:
            error.close()
            raise EventDeliveryError(str(error)) from error
        except (URLError, TimeoutError, OSError, http.client.HTTPException) as error:
            raise EventDeliveryError(str(error)) from error

        if not 200 <= status < 300:
            raise EventDeliveryError(f"API returned HTTP {status}")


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
