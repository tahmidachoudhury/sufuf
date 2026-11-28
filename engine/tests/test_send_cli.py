"""Sending crossings to the API from the CLI (#15)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import engine.__main__ as engine_main
from engine import config
from engine.tests.test_engine import CONFIG, bright_blobs, make_vertical_clip, write_config

def test_event_ids_are_unique_and_share_a_session():
    ids = engine_main.event_ids()
    first, second = next(ids), next(ids)
    assert first != second and first.split("-")[0] == second.split("-")[0]
    assert next(engine_main.event_ids()).split("-")[0] != first.split("-")[0]

def test_no_api_settings_means_counting_only(tmp_path, monkeypatch, caplog):
    monkeypatch.delenv("SUFUF_API_KEY", raising=False)
    monkeypatch.delenv("SUFUF_API_URL", raising=False)
    body = CONFIG.replace("  key: from-file", '  key: ""')
    cfg = config.load(write_config(tmp_path, body=body))
    assert engine_main.make_sender(cfg) is None
    assert "not sent" in caplog.text

class _Api(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.posts = []
        threading.Thread(target=self.serve_forever, daemon=True).start()

class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.posts.append((self.path, self.headers["X-API-Key"], body))
        receipt = json.dumps({"accepted": len(body["events"]), "duplicates": 0, "before_reset": 0,
                              "masjid_id": self.path.split("/")[4]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(receipt)))
        self.end_headers()
        self.wfile.write(receipt)

    def log_message(self, *args):
        pass

@pytest.fixture

def api():
    server = _Api()
    yield server
    server.shutdown()
    server.server_close()

def test_crossings_reach_the_api_with_event_ids(tmp_path, monkeypatch, api):
    monkeypatch.delenv("SUFUF_API_URL", raising=False)
    monkeypatch.setenv("SUFUF_API_KEY", "camera-key")
    monkeypatch.setattr(engine_main, "load_detector", lambda settings: bright_blobs)
    up = list(range(220, 20, -8))
    clip = make_vertical_clip(tmp_path / "up.avi", up + up[::-1])
    body = CONFIG.replace("http://localhost:3000/api/v1", f"http://127.0.0.1:{api.server_address[1]}")
    cfg = config.load(write_config(tmp_path, source_value=str(clip), body=body))

    result = engine_main.run_and_send(cfg, flush_timeout=5)

    assert result.counts == {"in": 1, "out": 1}
    events = [e for path, key, body in api.posts for e in body["events"]]
    assert [e["direction"] for e in events] == ["out", "in"]
    assert all(p == "/api/v1/masjids/test/events" and k == "camera-key" for p, k, _ in api.posts)
    assert all(b["camera_id"] == "door" for _, _, b in api.posts)
    assert len({e["event_id"] for e in events}) == 2

def test_old_style_url_with_api_v1_still_posts_to_the_right_path(tmp_path, monkeypatch, api):
    monkeypatch.delenv("SUFUF_API_URL", raising=False)
    monkeypatch.setenv("SUFUF_API_KEY", "camera-key")
    body = CONFIG.replace("http://localhost:3000/api/v1", f"http://127.0.0.1:{api.server_address[1]}/api/v1/")
    sender = engine_main.make_sender(config.load(write_config(tmp_path, body=body)))
    sender.enqueue("in", "2026-11-28T12:30:05Z")
    assert sender.wait_until_empty(timeout=3)
    sender.close(timeout=3)
    assert api.posts[0][0] == "/api/v1/masjids/test/events"

def test_empty_environment_values_fall_back_to_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SUFUF_API_KEY", "")
    monkeypatch.setenv("SUFUF_API_URL", "")
    sender = engine_main.make_sender(config.load(write_config(tmp_path)))
    try:
        assert sender is not None
    finally:
        sender.close(timeout=1)
