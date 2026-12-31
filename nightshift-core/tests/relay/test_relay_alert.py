"""incidents T1: the alert sender in the relay core (plan incidents v1, acceptance check 1).

Runs relay/test/alert.test.js under ``node --test`` (fires with fixed fields only, the 5-minute repeat,
the limits, the error answers, the test alert), then drives the local relay over HTTP: its fires are
kept in memory for later tasks, and a key that holds its fires still validates against the key schema.
Without node these tests fail, never skip.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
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


def test_shim_and_formats_describe_the_fire():
    shim = (RELAY / "SHIM.md").read_text()
    assert "config.fire(fields)" in shim and "config.limits" in shim and "seven things" in shim
    assert "429 fire-refused" in shim and "502 fire-failed" in shim
    formats = (CORE / "docs" / "formats.md").read_text()
    assert "`fires` (each time the alert sender fired the alert task" in formats
