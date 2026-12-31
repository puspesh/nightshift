"""incidents T1: the alert sender in the relay core (plan incidents v1, acceptance check 1).

Runs relay/test/alert.test.js under ``node --test`` (fires with fixed fields only, the 5-minute repeat,
the limits, the error answers, the test alert), then drives the local relay over HTTP: its fires are
kept in memory for later tasks, and a key that holds its fires still validates against the key schema.
Without node these tests fail, never skip.
"""

from __future__ import annotations

import http.server
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from local_relay import LocalRelay

CORE = Path(__file__).resolve().parents[2]
RELAY = CORE / "relay"

SECRETS = {"KEYS_TOKEN": "made-up-keys-pass", "HEALTH_TOKEN": "made-up-health-pass",
           "UPTIME_TOKEN": "made-up-uptime-pass", "WATCHER_SECRET": "made-up-watcher-pass"}
TABLE = {
    "routes": {"health": {"token": "${HEALTH_TOKEN}"}, "keys": {"token": "${KEYS_TOKEN}"},
               "uptime": {"token": "${UPTIME_TOKEN}"}},
    "senders": [{"name": "example-watcher", "kind": "uptime", "secret": "${WATCHER_SECRET}"}],
    "monitors": [
        {"monitor": "example-site-home", "factory": "example-site", "severity": "urgent",
         "target": "https://example.com/", "sender": "example-watcher"},
        {"monitor": "example-site-api", "factory": "example-site", "severity": "normal",
         "target": "https://example.com/api", "sender": "example-watcher"},
    ],
}
DOWN = {"monitor": "example-site-home", "state": "down", "incident": "inc-7", "since": "2026-12-31T01:59:00Z"}


def test_the_alert_sender_passes_its_node_tests():
    node = shutil.which("node")
    assert node, "node is not installed: the relay's tests need it (they fail rather than skip)"
    out = subprocess.run([node, "--test", str(RELAY / "test" / "alert.test.js")], cwd=CORE, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stdout[-4000:] + out.stderr[-2000:]
    assert re.search(r"^# pass [1-9][0-9]*$", out.stdout, re.M)
    assert re.search(r"^# fail 0$", out.stdout, re.M)


def _key_validator():
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    docs = [json.loads(p.read_text()) for p in (CORE / "schemas").rglob("*.json")]
    reg = referencing.Registry().with_resources(
        [(d["$id"], referencing.Resource.from_contents(d)) for d in docs if "$id" in d])
    schema = json.loads((CORE / "schemas/records/relay-event.json").read_text())
    key = dict(schema["$defs"]["key"], **{"$defs": schema["$defs"], "$id": schema["$id"] + "#key"})
    return jsonschema.Draft202012Validator(key, registry=reg)


def test_the_local_relay_keeps_fires_in_memory_and_refuses_over_the_limit():
    with LocalRelay(TABLE, SECRETS, now="2026-12-31T02:00:00Z", at_once=1) as relay:
        assert relay.fires() == []
        assert relay.post("example-watcher", DOWN, secret=SECRETS["WATCHER_SECRET"]) == \
            (200, {"ok": True, "result": "opened"})
        fires = relay.fires()
        assert len(fires) == 1 and fires[0]["key"] == "example-site-home:inc-7" and fires[0]["kind"] == "down"
        assert fires[0]["test"] is False and fires[0]["repeat"] == 0

        relay.set_time("2026-12-31T02:03:00Z")
        api = {**DOWN, "monitor": "example-site-api", "incident": "inc-8"}
        status, body = relay.post("example-watcher", api, secret=SECRETS["WATCHER_SECRET"])
        assert (status, body["error"], body["kept"]) == (429, "fire-refused", True)
        assert len(relay.fires()) == 1

        status, out = relay.get("keys?open=1", token=SECRETS["KEYS_TOKEN"])
        assert status == 200
        refused = next(k for k in out["keys"] if k["monitor"] == "example-site-api")
        assert refused["closed_at"] is None
        assert [(f["result"], f["reason"]) for f in refused["fires"]] == [("refused", "at_once")]
        v = _key_validator()
        for key in out["keys"]:
            assert not list(v.iter_errors(key)), key


def test_a_failed_fire_is_an_error_answer_and_the_key_is_kept():
    with LocalRelay(TABLE, SECRETS, now="2026-12-31T02:00:00Z", at_once=5) as relay:
        relay.set_fire("fail")
        status, body = relay.post("example-watcher", DOWN, secret=SECRETS["WATCHER_SECRET"])
        assert (status, body["error"], body["result"]) == (502, "fire-failed", "opened")
        assert relay.fires() == []
        relay.set_fire("ok")
        relay.set_time("2026-12-31T02:05:00Z")
        assert relay.post("example-watcher", DOWN, secret=SECRETS["WATCHER_SECRET"])[0] == 200
        assert [f["kind"] for f in relay.fires()] == ["still-down"]
        _, out = relay.get("keys", token=SECRETS["KEYS_TOKEN"])
        assert [f["result"] for f in out["keys"][0]["fires"]] == ["failed", "sent"]


def test_the_weekly_test_alert_fires_through_the_local_relay():
    with LocalRelay(TABLE, SECRETS, now="2026-12-31T02:00:00Z", at_once=5) as relay:
        status, out = relay.tick("weekly")
        assert status == 200 and out["fired"] == 1
        assert [(f["test"], f["monitor"], f["factory"]) for f in relay.fires()] == \
            [(True, "relay-test", "example-site")]


class Site:
    """A local site whose status the test sets, served on 127.0.0.1."""

    def __init__(self):
        self.status = 200
        site = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(site.status)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_the_local_relay_probes_builtin_targets_and_fires_on_an_outage():
    target = "https://example.org/"
    table = {**TABLE, "monitors": TABLE["monitors"] + [
        {"monitor": "example-app-home", "factory": "example-app", "severity": "urgent", "target": target,
         "check": {"expect_status": 200, "timeout_ms": 2000}},
        {"monitor": "example-app-api", "factory": "example-app", "severity": "normal",
         "target": "https://example.org/api", "check": {"expect_status": 200, "timeout_ms": 2000}}]}
    site = Site()
    try:
        with LocalRelay(table, SECRETS, now="2026-12-31T02:00:00Z", at_once=5, targets={target: site.url}) as relay:
            site.status = 503
            for when in ("02:05", "02:10"):
                relay.set_time(f"2026-12-31T{when}:00Z")
                relay.tick("5m")
            _, out = relay.get("uptime", token=SECRETS["UPTIME_TOKEN"])
            states = {c["monitor"]: c["state"] for c in out["checks"] if c["by"] == "relay"}
            # The api target has no local address, so its probe rejects: no answer is a failure too.
            assert states == {"example-app-home": "down", "example-app-api": "down"}
            assert sorted(f["monitor"] for f in relay.fires()) == ["example-app-api", "example-app-home"]
            site.status = 200
            for when in ("02:15", "02:20"):
                relay.set_time(f"2026-12-31T{when}:00Z")
                relay.tick("5m")
            _, out = relay.get("uptime?monitor=example-app-home", token=SECRETS["UPTIME_TOKEN"])
            assert [(c["state"], c["key"]) for c in out["checks"]] == [("up", None)]
    finally:
        site.close()


def test_without_targets_the_local_relay_has_no_probe():
    table = {**TABLE, "monitors": TABLE["monitors"] + [
        {"monitor": "example-app-home", "factory": "example-app", "severity": "urgent",
         "target": "https://example.org/", "check": {"expect_status": 200, "timeout_ms": 1000}}]}
    with LocalRelay(table, SECRETS, now="2026-12-31T02:00:00Z") as relay:
        for when in ("02:05", "02:10"):
            relay.set_time(f"2026-12-31T{when}:00Z")
            relay.tick("5m")
        _, out = relay.get("uptime?monitor=example-app-home", token=SECRETS["UPTIME_TOKEN"])
        assert out["checks"][0]["state"] == "unknown" and relay.fires() == []


def test_shim_and_formats_describe_the_fire():
    shim = (RELAY / "SHIM.md").read_text()
    assert "config.fire(fields)" in shim and "config.limits" in shim and "seven things" in shim
    assert "429 fire-refused" in shim and "502 fire-failed" in shim
    formats = (CORE / "docs" / "formats.md").read_text()
    assert "`fires` (each time the alert sender fired the alert task" in formats
