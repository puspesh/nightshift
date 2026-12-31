"""host v1 T2: the host routes and deploy events in the relay core (acceptance check 1).

Runs relay/test/host.test.js under ``node --test`` against the fake host, and drives the same routes
over localhost through the local relay with the fake host as its backend. Without node these tests
fail, never skip. Every name, secret and address here is made up.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
CORE = HERE.parents[1]
RELAY = CORE / "relay"
sys.path.insert(0, str(CORE / "tests" / "effects"))

from local_relay import LocalRelay  # noqa: E402
from effects_support import HASH_A, Project  # noqa: E402

from nslib import NeedsOwner, triage  # noqa: E402

yaml = pytest.importorskip("yaml")

SECRETS = {"HEALTH_TOKEN": "made-up-health-token", "KEYS_TOKEN": "made-up-keys-token",
           "UPTIME_TOKEN": "made-up-uptime-token", "STATUS_TOKEN": "made-up-status-token",
           "DEPLOYS_TOKEN": "made-up-deploys-token", "LOGS_TOKEN": "made-up-logs-token",
           "ROLLBACK_TOKEN": "made-up-rollback-token", "PROMOTE_TOKEN": "made-up-promote-token",
           "WATCHER_SECRET": "made-up-watcher-secret", "HOST_SECRET": "made-up-host-secret"}
ROUTES = ("health", "keys", "uptime", "status", "deploys", "logs", "rollback", "promote")
TABLE = {
    "routes": {r: {"token": "${" + r.upper() + "_TOKEN}"} for r in ROUTES},
    "senders": [{"name": "example-watcher", "kind": "uptime", "secret": "${WATCHER_SECRET}"},
                {"name": "example-host", "kind": "deploy", "secret": "${HOST_SECRET}"}],
    "monitors": [{"monitor": "example-site-home", "factory": "example-site", "severity": "urgent",
                  "target": "https://example.com/", "sender": "example-watcher"},
                 {"monitor": "example-site-deploys", "factory": "example-site", "severity": "urgent",
                  "target": "https://example.com/", "sender": "example-host"}],
}
NOW = "2026-12-31T10:00:00Z"
INCIDENT = "example-site-home:inc-1"
DOWN = {"monitor": "example-site-home", "state": "down", "incident": "inc-1", "since": "2026-12-31T09:58:00Z"}


def token(route: str) -> str:
    return SECRETS[route.upper() + "_TOKEN"]


def test_the_host_routes_pass_their_node_tests():
    node = shutil.which("node")
    assert node, "node is not installed: the relay's host tests need it (they fail rather than skip)"
    out = subprocess.run([node, "--test", str(RELAY / "test" / "host.test.js")], cwd=CORE, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stdout[-4000:] + out.stderr[-2000:]
    assert re.search(r"^# pass [1-9][0-9]*$", out.stdout, re.M)
    assert re.search(r"^# fail 0$", out.stdout, re.M)


@pytest.fixture
def relay():
    with LocalRelay(TABLE, SECRETS, now=NOW, at_once=10, host={"capabilities": {}, "switches": {}}) as r:
        for commit in ("c1", "c2"):
            r.fake("deploy", target="site", commit=commit)
        yield r


def change(relay, route, body, tok=None):
    return relay.request("POST", f"/{route}", body, token=token(route) if tok is None else tok)


def test_over_localhost_a_rollback_runs_once_and_status_shows_it(relay):
    assert relay.post("example-watcher", DOWN, secret=SECRETS["WATCHER_SECRET"])[0] == 200
    body = {"target": "site", "to": "dpl-0001", "incident": INCIDENT, "effect": "intent-rb-1"}
    assert change(relay, "rollback", body, tok="made-up-wrong-token") == (401, {"ok": False, "error": "refused"})
    assert change(relay, "rollback", {k: v for k, v in body.items() if k != "effect"})[1]["error"] == "no-effect-key"
    status, out = change(relay, "rollback", body)
    assert status == 200 and out["live"] == "dpl-0001" and out["key"] == f"rollback:{INCIDENT}:dpl-0001"
    # The checking agent reads the result through status, not from the caller.
    status, live = relay.request("GET", "/status?target=site", token=token("status"))
    assert status == 200 and live["live"] == "dpl-0001" and live["status"]["check"] == "pass"
    # The same incident and target deploy again, under another effect key: refused.
    assert change(relay, "rollback", dict(body, effect="intent-rb-2"))[1]["error"] == "repeated"
    assert len(relay.fake("listDeploys", target="site")["ok"]["changes"]) == 1


def test_over_localhost_a_recovered_incident_is_never_rolled_back(relay):
    relay.post("example-watcher", DOWN, secret=SECRETS["WATCHER_SECRET"])
    relay.post("example-watcher", dict(DOWN, state="up"), secret=SECRETS["WATCHER_SECRET"])
    body = {"target": "site", "to": "dpl-0001", "incident": INCIDENT, "effect": "intent-rb-1"}
    assert change(relay, "rollback", body) == (409, {"ok": False, "error": "closed-key"})
    assert relay.fake("listDeploys", target="site")["ok"]["live"] == "dpl-0002"


def test_over_localhost_a_test_alert_never_rolls_back(relay):
    relay.post("example-watcher", dict(DOWN, test=True), secret=SECRETS["WATCHER_SECRET"])
    _, keys = relay.get("keys", token=token("keys"))
    [key] = keys["keys"]
    assert key["test"] is True
    out = change(relay, "rollback", {"target": "site", "to": "dpl-0001", "incident": key["id"], "effect": "intent-rb-1"})
    assert out == (422, {"ok": False, "error": "test-key"})
    assert relay.fake("listDeploys", target="site")["ok"]["live"] == "dpl-0002"


def test_over_localhost_a_deploy_event_fires_a_triage_line_never_urgent(relay):
    broken = relay.fake("deploy", target="site", commit="c3", state="failure")["ok"]
    event = relay.fake("deployEvent", deploy=broken)["ok"]
    body = {"deploy": event["deploy"], "state": event["state"],
            "environment": "production" if event["production"] else "preview"}
    assert relay.post("example-host", body, secret=SECRETS["HOST_SECRET"]) == (200, {"ok": True, "result": "stored"})
    assert relay.post("example-host", body, secret=SECRETS["HOST_SECRET"])[1]["result"] == "dropped"
    [fire] = relay.fires()
    # The fire's fixed fields make the triage line the incidents path takes.
    assert triage.line(fire) == "triage: example-site normal dpl-0003 deploy failure"
    assert triage.parse(triage.line(fire))["severity"] == "normal"


# ---------------------------------------------------------------- the two keys

def test_the_ledger_refuses_a_second_rollback_of_the_same_pair(ns_root):
    """The registry entry's key (T1) stays the ledger's: target, from deploy, to deploy."""
    p = Project(ns_root)
    key = "target=site,from_deploy=dpl-0002,to_deploy=dpl-0001"
    first = p.run("dev-lead", "intent", "rollback_previous", "--factory", "dev", "--key", key,
                  "--content-hash", HASH_A, "--approval", p.approval())
    assert first["intent"]
    # A second intent of the same key is held: the first must be recovered, never run twice.
    with pytest.raises(NeedsOwner, match="with this key"):
        p.run("dev-lead", "intent", "rollback_previous", "--factory", "dev", "--key", key,
              "--content-hash", HASH_A, "--approval", p.approval())


def test_the_relay_key_and_the_ledger_key_name_the_same_rollback():
    """The relay keys by incident and target deploy; the ledger by target, from and to. Both are fixed."""
    entry = yaml.safe_load((CORE / "registry" / "effects" / "rollback_previous.yaml").read_text())
    assert entry["key"] == ["target", "from_deploy", "to_deploy"]
    core = (RELAY / "core.js").read_text()
    assert "`rollback:${raw.incident}:${raw.to}`" in core
    shim = (RELAY / "SHIM.md").read_text()
    assert "keys a rollback by the incident key and the target deploy" in shim
