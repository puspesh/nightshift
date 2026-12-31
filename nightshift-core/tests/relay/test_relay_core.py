"""relay T2: the relay core (plan relay v1, acceptance check 2).

Runs relay/test/*.test.js under ``node --test``, and checks the local relay serves the core over
localhost. Without node these tests fail, never skip, so a missing runtime is seen.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from local_relay import LocalRelay  # noqa: E402

CORE = HERE.parents[1]
RELAY = CORE / "relay"
PLATFORMS = re.compile(r"(?i)cloudflare|vercel|netlify|aws|lambda|durable object|uptimerobot|better ?stack|pingdom")

SECRETS = {"HEALTH_TOKEN": "made-up-health-token", "KEYS_TOKEN": "made-up-keys-token",
           "UPTIME_TOKEN": "made-up-uptime-token", "WATCHER_SECRET": "made-up-watcher-secret"}
TABLE = {
    "routes": {"health": {"token": "${HEALTH_TOKEN}"}, "keys": {"token": "${KEYS_TOKEN}"},
               "uptime": {"token": "${UPTIME_TOKEN}"}},
    "senders": [{"name": "example-watcher", "kind": "uptime", "secret": "${WATCHER_SECRET}"}],
    "monitors": [{"monitor": "example-site-home", "factory": "example-site", "severity": "urgent",
                  "target": "https://example.com/", "sender": "example-watcher"}],
}
DOWN = {"monitor": "example-site-home", "state": "down", "incident": None, "since": "2026-12-31T01:59:00Z"}


def node() -> str:
    path = shutil.which("node")
    assert path, "node is not installed: the relay core's tests need it (they fail rather than skip)"
    return path


def test_the_core_passes_its_node_tests():
    out = subprocess.run([node(), "--test", str(RELAY / "test" / "*.test.js")], cwd=CORE, capture_output=True,
                         text=True, timeout=120)
    summary = "\n".join(line for line in out.stdout.splitlines() if line.startswith(("# pass", "# fail", "not ok")))
    assert out.returncode == 0, out.stdout[-4000:] + out.stderr[-2000:]
    assert re.search(r"^# pass [1-9][0-9]*$", out.stdout, re.M), summary
    assert re.search(r"^# fail 0$", out.stdout, re.M), summary


def test_the_local_relay_serves_the_core():
    with LocalRelay(TABLE, SECRETS) as relay:
        assert relay.get("health")[0] == 401
        status, body = relay.get("health", token=SECRETS["HEALTH_TOKEN"])
        assert status == 200 and body["version"] == (RELAY / "VERSION").read_text().strip()
        assert relay.post("example-watcher", DOWN, secret="made-up-wrong")[0] == 401
        status, body = relay.post("example-watcher", DOWN, secret=SECRETS["WATCHER_SECRET"])
        assert (status, body["result"]) == (200, "opened")
        relay.set_time("2026-12-31T02:01:00Z")
        assert relay.post("example-watcher", DOWN, secret=SECRETS["WATCHER_SECRET"])[1]["result"] == "dropped"
        relay.set_time("2027-01-01T02:00:00Z")
        assert relay.tick("5m")[0] == 200
        status, body = relay.get("keys", token=SECRETS["KEYS_TOKEN"])
        assert status == 200
        assert [(k["id"], k["closed_by"]) for k in body["keys"]] == [
            ("example-site-home:2026-12-31T01:59:00Z", "timeout")]
        assert relay.get("status", token=SECRETS["HEALTH_TOKEN"])[0] == 401  # no token for it in this table
        assert relay.request("POST", "/_local/tick", {"schedule": "weekly"})[0] == 401  # control needs its token


def test_core_and_its_tests_name_no_platform():
    for path in [RELAY / "core.js", *sorted((RELAY / "test").glob("*.js")), HERE / "local_relay.py", Path(__file__)]:
        text = path.read_text()
        if path == Path(__file__):
            text = text.replace(PLATFORMS.pattern, "")
        assert not PLATFORMS.search(text), path.name


def test_the_core_has_no_dependencies_and_no_platform_calls():
    src = (RELAY / "core.js").read_text()
    imports = re.findall(r"\bimport\b[^;]*?\bfrom\s+[\"']([^\"']+)[\"']", src)
    assert imports == ["./checks.js"], imports  # its one import: the builtin checks beside it
    assert not re.search(r"\brequire\(|\bimport\(", src)
    checks = (RELAY / "checks.js").read_text()
    # checks.js imports nothing, so it reaches the network only through config.probe
    assert not re.search(r"\bimport\b|\brequire\(", checks.replace("imports nothing", ""))
    assert not re.search(r"\bfetch\(|\bprocess\.|\bBuffer\b|\bDate\.now\(", checks)
    assert not re.search(r"\bfetch\(|\bprocess\.|\bBuffer\b|\bDate\.now\(", src)  # no platform or ambient calls


def test_shim_md_names_what_a_platform_gives():
    text = (RELAY / "SHIM.md").read_text()
    for needed in ("compare-and-set", "read-after-write", "clock", "tick", "secret", "every 5 minutes", "once a week"):
        assert needed in text, needed
