"""S13 end to end: the relay's built-in checks see a site go down, repeat and recover, and a role reads the
key through ``ns.py relay keys`` from the packaged skill (relay, acceptance check 5).

The project is set up with ``/factory init`` from the unpacked zip, its nightshift.yaml carrying a
``relay`` block that the validator passes. No relay is deployed (R-14), so the local relay
(tests/relay/local_relay.py) runs ``relay/core.js`` in its place, and the block's address is pointed at it
for the calls: the one line of the project this test changes by hand. The local relay is given a probe,
the sixth thing relay/SHIM.md says a shim gives, which sends the route table's made-up https target to a
small local site the test turns up and down. Every token, secret and address here is made up.
"""

from __future__ import annotations

import http.server
import json
import re
import sys
import threading

import pytest

from e2e_support import CORE, Project, block, build_and_unpack, fm
from test_scenario import NIGHTSHIFT, PRINCIPLES

sys.path.insert(0, str(CORE / "tests" / "relay"))
import local_relay  # noqa: E402
from local_relay import LocalRelay  # noqa: E402

VERSION = (CORE / "relay" / "VERSION").read_text().strip()
TARGET = "https://example-site.invalid/"
TOKENS = {"health": "made-up-health-pass", "keys": "made-up-keys-pass", "uptime": "made-up-uptime-pass"}
SECRETS = {f"RELAY_{r.upper()}_TOKEN": t for r, t in TOKENS.items()}
TABLE = {
    "routes": {r: {"token": f"${{RELAY_{r.upper()}_TOKEN}}"} for r in TOKENS},
    "senders": [],
    "monitors": [{"monitor": "example-site", "factory": "dev", "severity": "urgent", "target": TARGET,
                  "check": {"expect_status": 200, "timeout_ms": 2000}}],
}
RELAY_BLOCK = f"relay:\n  version: \"{VERSION}\"\n  url: https://relay.example.invalid\n  routes: [health, keys, uptime]\n"
PLATFORMS = re.compile(r"(?i)cloudflare|vercel|netlify|aws|lambda|durable object|uptimerobot|better ?stack|pingdom")

# The probe a shim gives (relay/SHIM.md, 6): it requests the address and resolves to { status, ms }, or
# rejects on a timeout or no answer. Here the made-up https target is sent to the local site (TARGETS).
PROBE = """const config = { table: conf.table, secret: (name) => conf.secrets[name],
  probe: async (url, timeoutMs) => {
    const started = Date.now();
    const res = await fetch(TARGETS[url], { signal: AbortSignal.timeout(timeoutMs) });
    return { status: res.status, ms: Date.now() - started };
  } };"""
PLAIN = "const config = { table: conf.table, secret: (name) => conf.secrets[name] };"


class Site:
    """A local site whose answer the test sets: 200 when up, 503 when down."""

    def __init__(self):
        self.status = 200
        site = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(site.status)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


@pytest.fixture
def site():
    s = Site()
    yield s
    s.close()


@pytest.fixture
def relay(site, monkeypatch):
    """The local relay, given the probe a platform shim gives."""
    assert local_relay.SERVER.count(PLAIN) == 1
    probe = PROBE.replace("TARGETS[url]", f"({json.dumps({TARGET: site.url})})[url]")
    monkeypatch.setattr(local_relay, "SERVER", local_relay.SERVER.replace(PLAIN, probe))
    with LocalRelay(TABLE, SECRETS, now="2026-12-30T12:00:00Z") as r:
        yield r


@pytest.fixture
def project(tmp_path, skill, relay):
    """/factory init with the relay block, then the block's address pointed at the local relay."""
    p = Project(tmp_path, skill)
    for name, value in SECRETS.items():
        p.env[name] = value  # each role's route token, from the environment by its secret name
    (p.files / "principles.md").write_text(PRINCIPLES)
    out = p.ok("orchestrator", "init", body=fm({"short": "Set up nightshift"},
                                               block("nightshift.yaml", NIGHTSHIFT + RELAY_BLOCK) + "\n"
                                               + block("principles.md", PRINCIPLES, "markdown")))
    change = {"id": out["change"], "hash": out["hash"], "short": "Set up nightshift",
              "path": f"changes/{out['change']}.md"}
    assert p.validate(change["id"])["findings"] == []
    p.approve_change(change)
    p.drive(change["id"], {"orchestrator": (None, None), "steward": (None, None)})
    ns = p.root / "nightshift.yaml"
    text = ns.read_text()
    assert "url: https://relay.example.invalid" in text
    ns.write_text(text.replace("https://relay.example.invalid", relay.url))
    return p


def at(relay, when: str):
    assert relay.set_time(when)[0] == 200
    status, out = relay.tick("5m")
    assert status == 200, out
    return out


def keys(p: Project, role: str, *args) -> dict:
    return p.ok(role, "relay", "keys", *args)


def mine(out: dict) -> list:
    return [k for k in out["keys"] if k["monitor"] == "example-site"]


# --------------------------------------------------------------------------


def test_the_builtin_checks_see_a_site_go_down_repeat_and_recover(project, relay, site):
    p = project
    health = p.ok("orchestrator", "relay", "health")
    assert health["version"] == VERSION and health["version_matches"] is True
    assert p.json("status/tools.json")["relay"]["state"] == "up"

    # Up: two passes, no key.
    at(relay, "2026-12-30T12:00:00Z")
    at(relay, "2026-12-30T12:05:00Z")
    assert mine(keys(p, "orchestrator")) == []

    # Down: one failure opens nothing, the second opens a key with the relay's own incident id.
    site.status = 503
    at(relay, "2026-12-30T12:10:00Z")
    assert mine(keys(p, "orchestrator", "--open")) == []
    at(relay, "2026-12-30T12:15:00Z")
    out = keys(p, "steward", "--open")  # any role reads it; only the orchestrator writes tools.json
    [key] = mine(out)
    assert (key["factory"], key["severity"], key["closed_at"]) == ("dev", "urgent", None)
    assert key["incident"] == "relay-20261230T121000Z" and key["opened_at"] == "2026-12-30T12:15:00Z"
    assert [e["kind"] for e in out["events"] if e["outage"] == key["id"]] == ["down"]

    # It repeats: still down 5 minutes later is one still-down event on the same key, not a new key.
    at(relay, "2026-12-30T12:20:00Z")
    out = keys(p, "orchestrator", "--open")
    assert [k["id"] for k in mine(out)] == [key["id"]]
    assert [e["kind"] for e in out["events"] if e["outage"] == key["id"]] == ["down", "still-down"]

    # Recover: one pass keeps it open, the second closes it, and a later outage gets a new key.
    site.status = 200
    at(relay, "2026-12-30T12:25:00Z")
    assert [k["id"] for k in mine(keys(p, "orchestrator", "--open"))] == [key["id"]]
    at(relay, "2026-12-30T12:30:00Z")
    assert mine(keys(p, "orchestrator", "--open")) == []
    out = keys(p, "orchestrator")
    [closed] = mine(out)
    assert (closed["id"], closed["closed_by"]) == (key["id"], "up")
    assert [e["kind"] for e in out["events"] if e["outage"] == key["id"]] == ["down", "still-down", "up"]
    line = p.json("status/tools.json")["relay"]
    assert line["state"] == "up" and isinstance(line["response_ms"], int)

    # No token, no free text: the route tokens appear in no file of the project.
    for f in p.root.rglob("*"):
        if f.is_file():
            text = f.read_text(errors="replace")
            assert not any(t in text for t in TOKENS.values()), f


def test_a_role_without_its_token_reads_nothing(project, relay):
    p = project
    p.env.pop("RELAY_KEYS_TOKEN")
    code, out = p.run("orchestrator", "relay", "keys")
    assert code == 3 and "RELAY_KEYS_TOKEN" in out["error"]["message"], out
    assert p.json("status/tools.json")["relay"]["state"] == "unknown"


def test_the_contract_names_no_platform_and_shim_md_names_what_one_gives():
    adapters = (CORE / "docs" / "adapters.md").read_text()
    contract = adapters[adapters.index("\n## uptime\n"):adapters.index("\n## task_store\n")]
    assert "## relay" in contract and not PLATFORMS.search(contract)
    for f in (CORE / "relay").rglob("*.js"):
        assert not PLATFORMS.search(f.read_text()), f
    shim = (CORE / "relay" / "SHIM.md").read_text()
    assert "## The six things a shim provides" in shim
    for thing in ("Requests in and out", "A store", "The clock", "A timer", "Secrets", "A probe"):
        assert f"**{thing}" in shim, thing
    assert "read-after-write" in shim and "compare-and-set" in shim
