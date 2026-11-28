from __future__ import annotations

from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
import unittest

from engine.event_sender import EventSender, EventSenderConfig


class _FakeApi(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _FakeApiHandler)
        self.response_status = 200
        self.response_delay = 0.0
        self.requests: list[dict[str, object]] = []
        self.lock = threading.Lock()
        self.request_received = threading.Condition(self.lock)
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self.server_address
        return f"http://{host}:{port}"

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.shutdown()
        self.server_close()
        self.thread.join(timeout=1)

    def set_response(self, status: int, delay: float = 0.0) -> None:
        with self.lock:
            self.response_status = status
            self.response_delay = delay

    def wait_for_request_count(self, count: int, timeout: float = 2.0) -> bool:
        deadline = time.monotonic() + timeout
        with self.request_received:
            while len(self.requests) < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self.request_received.wait(timeout=remaining)
            return True


class _FakeApiHandler(BaseHTTPRequestHandler):
    server: _FakeApi

    def do_POST(self) -> None:
        content_length = int(self.headers["Content-Length"])
        payload = json.loads(self.rfile.read(content_length))
        with self.server.request_received:
            status = self.server.response_status
            delay = self.server.response_delay
            self.server.requests.append(
                {
                    "path": self.path,
                    "api_key": self.headers["X-API-Key"],
                    "content_type": self.headers["Content-Type"],
                    "payload": payload,
                    "status": status,
                }
            )
            self.server.request_received.notify_all()

        if delay:
            time.sleep(delay)
        self.send_response(status)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


class EventSenderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.api = _FakeApi()
        self.api.start()
        self.senders: list[EventSender] = []

    def tearDown(self) -> None:
        for sender in self.senders:
            try:
                sender.close(timeout=2)
            except TimeoutError:
                pass
        self.api.stop()

    def make_sender(self, **overrides: object) -> EventSender:
        values: dict[str, object] = {
            "api_url": self.api.url,
            "api_key": "test-key",
            "masjid_id": "east-london",
            "camera_id": "main-door",
            "batch_size": 10,
            "flush_interval": 0.05,
            "request_timeout": 1.0,
            "initial_backoff": 0.02,
            "max_backoff": 0.05,
        }
        values.update(overrides)
        sender = EventSender(EventSenderConfig(**values))
        self.senders.append(sender)
        return sender

    def test_sends_exact_endpoint_header_payload_order_and_timestamps(self) -> None:
        sender = self.make_sender(batch_size=3, flush_interval=1.0)
        timestamps = [
            "2026-11-28T12:30:05Z",
            "2026-11-28T12:30:06Z",
            "2026-11-28T12:30:07Z",
        ]

        sender.enqueue("in", timestamps[0])
        sender.enqueue("out", timestamps[1])
        sender.enqueue("in", timestamps[2])

        self.assertTrue(sender.wait_until_empty(timeout=2))
        self.assertEqual(len(self.api.requests), 1)
        request = self.api.requests[0]
        self.assertEqual(request["path"], "/api/v1/masjids/east-london/events")
        self.assertEqual(request["api_key"], "test-key")
        self.assertEqual(request["content_type"], "application/json")
        self.assertEqual(
            request["payload"],
            {
                "camera_id": "main-door",
                "events": [
                    {"direction": "in", "timestamp": timestamps[0]},
                    {"direction": "out", "timestamp": timestamps[1]},
                    {"direction": "in", "timestamp": timestamps[2]},
                ],
            },
        )

    def test_flushes_partial_batch_after_interval(self) -> None:
        sender = self.make_sender(batch_size=10, flush_interval=0.05)
        sender.enqueue("in", "2026-11-28T12:30:05Z")

        self.assertTrue(sender.wait_until_empty(timeout=2))
        self.assertEqual(len(self.api.requests), 1)
        events = self.api.requests[0]["payload"]["events"]
        self.assertEqual(len(events), 1)

    def test_failed_batch_is_retried_without_loss_or_reordering(self) -> None:
        self.api.set_response(503)
        sender = self.make_sender(batch_size=3, flush_interval=1.0)
        timestamps = [
            "2026-11-28T12:30:05Z",
            "2026-11-28T12:30:06Z",
            "2026-11-28T12:30:07Z",
        ]
        for index, timestamp in enumerate(timestamps):
            sender.enqueue("in" if index != 1 else "out", timestamp)

        self.assertTrue(self.api.wait_for_request_count(1))
        self.assertEqual(sender.pending_count, 3)
        self.api.set_response(200)

        self.assertTrue(sender.wait_until_empty(timeout=2))
        successful = [request for request in self.api.requests if request["status"] == 200]
        self.assertGreaterEqual(len(successful), 1)
        delivered = successful[0]["payload"]["events"]
        self.assertEqual([event["timestamp"] for event in delivered], timestamps)

    def test_enqueue_is_not_blocked_by_slow_http_request(self) -> None:
        self.api.set_response(200, delay=0.4)
        sender = self.make_sender(batch_size=1, flush_interval=1.0)
        sender.enqueue("in", "2026-11-28T12:30:05Z")
        self.assertTrue(self.api.wait_for_request_count(1))

        started = time.monotonic()
        sender.enqueue("out", "2026-11-28T12:30:06Z")
        elapsed = time.monotonic() - started

        self.assertLess(elapsed, 0.1)
        self.assertTrue(sender.wait_until_empty(timeout=2))

    def test_close_flushes_without_waiting_for_normal_interval(self) -> None:
        sender = self.make_sender(batch_size=10, flush_interval=60.0)
        sender.enqueue("in", "2026-11-28T12:30:05Z")

        sender.close(timeout=2)

        self.assertEqual(sender.pending_count, 0)
        self.assertEqual(len(self.api.requests), 1)

    def test_datetime_is_converted_to_utc_at_enqueue_time(self) -> None:
        sender = self.make_sender(batch_size=1)
        captured = datetime(
            2026,
            11,
            28,
            13,
            30,
            5,
            tzinfo=timezone(timedelta(hours=1)),
        )

        sender.enqueue("in", captured)

        self.assertTrue(sender.wait_until_empty(timeout=2))
        event = self.api.requests[0]["payload"]["events"][0]
        self.assertEqual(event["timestamp"], "2026-11-28T12:30:05Z")

    def test_string_timestamp_is_validated_and_converted_to_utc(self) -> None:
        sender = self.make_sender(batch_size=1)

        sender.enqueue("in", "2026-11-28T13:30:05+01:00")

        self.assertTrue(sender.wait_until_empty(timeout=2))
        event = self.api.requests[0]["payload"]["events"][0]
        self.assertEqual(event["timestamp"], "2026-11-28T12:30:05Z")

    def test_accepts_string_timestamp_with_trailing_z(self) -> None:
        sender = self.make_sender(batch_size=1)

        sender.enqueue("in", "2026-11-28T12:30:05Z")

        self.assertTrue(sender.wait_until_empty(timeout=2))
        event = self.api.requests[0]["payload"]["events"][0]
        self.assertEqual(event["timestamp"], "2026-11-28T12:30:05Z")

    def test_environment_overrides_url_and_key(self) -> None:
        config = EventSenderConfig.with_environment_overrides(
            api_url="https://config.invalid",
            api_key="config-key",
            masjid_id="east-london",
            camera_id="main-door",
            environment={
                "SUFUF_API_URL": self.api.url,
                "SUFUF_API_KEY": "environment-key",
            },
        )

        self.assertEqual(config.api_url, self.api.url)
        self.assertEqual(config.api_key, "environment-key")

    def test_rejects_invalid_event_values(self) -> None:
        sender = self.make_sender()

        with self.assertRaises(ValueError):
            sender.enqueue("sideways", "2026-11-28T12:30:05Z")
        with self.assertRaises(ValueError):
            sender.enqueue("in", "")
        with self.assertRaises(ValueError):
            sender.enqueue("in", datetime(2026, 11, 28, 12, 30, 5))
        with self.assertRaises(ValueError):
            sender.enqueue("in", "2026-11-28T12:30:05")
        with self.assertRaises(ValueError):
            sender.enqueue("in", "not-a-timestamp")
        with self.assertRaises(ValueError):
            sender.enqueue("in", 123)  # type: ignore[arg-type]

    def test_rejects_nonfinite_numeric_config_values(self) -> None:
        base: dict[str, object] = {
            "api_url": self.api.url,
            "api_key": "test-key",
            "masjid_id": "east-london",
            "camera_id": "main-door",
        }
        invalid_values = {
            "batch_size": float("inf"),
            "flush_interval": float("nan"),
            "request_timeout": float("inf"),
            "initial_backoff": float("-inf"),
            "max_backoff": float("nan"),
        }

        for setting, value in invalid_values.items():
            with self.subTest(setting=setting), self.assertRaises(ValueError):
                EventSenderConfig(**base, **{setting: value})

    def test_rejects_api_url_query_and_fragment(self) -> None:
        for api_url in (
            "https://example.com/base?tenant=east-london",
            "https://example.com/base?",
            "https://example.com/base#events",
            "https://example.com/base#",
        ):
            with self.subTest(api_url=api_url), self.assertRaises(ValueError):
                EventSenderConfig(
                    api_url=api_url,
                    api_key="test-key",
                    masjid_id="east-london",
                    camera_id="main-door",
                )

    def test_sends_event_id_when_given(self) -> None:
        sender = self.make_sender(batch_size=2, flush_interval=1.0)
        sender.enqueue("in", "2026-11-28T12:30:05Z", event_id="3f9a1c2e-000001-track-4")
        sender.enqueue("out", "2026-11-28T12:30:06Z")

        self.assertTrue(sender.wait_until_empty(timeout=2))
        events = self.api.requests[0]["payload"]["events"]
        self.assertEqual(events[0]["event_id"], "3f9a1c2e-000001-track-4")
        self.assertNotIn("event_id", events[1])

    def test_rejects_empty_event_id(self) -> None:
        sender = self.make_sender()
        with self.assertRaises(ValueError):
            sender.enqueue("in", "2026-11-28T12:30:05Z", event_id="")

    def test_client_error_drops_the_batch_and_later_events_still_go(self) -> None:
        self.api.set_response(400)
        sender = self.make_sender(batch_size=1, flush_interval=1.0)
        with self.assertLogs("engine.event_sender", level="ERROR"):
            sender.enqueue("in", "2026-11-28T12:30:05Z")
            self.assertTrue(sender.wait_until_empty(timeout=2))
        self.assertEqual(len(self.api.requests), 1)   # not retried

        self.api.set_response(200)
        sender.enqueue("out", "2026-11-28T12:30:06Z")
        self.assertTrue(sender.wait_until_empty(timeout=2))
        self.assertEqual(self.api.requests[-1]["payload"]["events"][0]["direction"], "out")

    def test_rate_limit_is_retried(self) -> None:
        self.api.set_response(429)
        sender = self.make_sender(batch_size=1, flush_interval=1.0)
        sender.enqueue("in", "2026-11-28T12:30:05Z")
        self.assertTrue(self.api.wait_for_request_count(2))
        self.assertEqual(sender.pending_count, 1)
        self.api.set_response(200)
        self.assertTrue(sender.wait_until_empty(timeout=2))

    def test_wrong_key_or_unknown_masjid_is_retried_not_dropped(self) -> None:
        for status in (401, 404):
            with self.subTest(status=status):
                self.api.set_response(status)
                sender = self.make_sender(batch_size=1, flush_interval=1.0)
                with self.assertLogs("engine.event_sender", level="ERROR"):
                    sender.enqueue("in", "2026-11-28T12:30:05Z")
                    self.assertTrue(self.api.wait_for_request_count(len(self.api.requests) + 2))
                self.assertEqual(sender.pending_count, 1)
                self.api.set_response(200)
                self.assertTrue(sender.wait_until_empty(timeout=2))

    def test_new_events_do_not_cut_the_backoff_short(self) -> None:
        self.api.set_response(503)
        sender = self.make_sender(batch_size=1, flush_interval=0.01, initial_backoff=0.5, max_backoff=0.5)
        sender.enqueue("in", "2026-11-28T12:30:05Z")
        self.assertTrue(self.api.wait_for_request_count(1))
        for second in range(6, 16):
            sender.enqueue("in", f"2026-11-28T12:30:{second:02d}Z")
            time.sleep(0.02)
        self.assertEqual(len(self.api.requests), 1)   # still inside the first 0.5 s backoff

    def test_empty_environment_variables_count_as_unset(self) -> None:
        cfg = EventSenderConfig.with_environment_overrides(
            api_url="http://file.example", api_key="file-key", masjid_id="m", camera_id="c",
            environment={"SUFUF_API_URL": "", "SUFUF_API_KEY": ""},
        )
        self.assertEqual((cfg.api_url, cfg.api_key), ("http://file.example", "file-key"))


if __name__ == "__main__":
    unittest.main()
