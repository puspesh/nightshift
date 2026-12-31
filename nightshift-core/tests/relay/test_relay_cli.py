"""The core side of the relay (plan relay v1, T4): acceptance check 4.

``ns.py relay health|keys`` against the local relay (tests/relay/local_relay.py), the relay line of
status/tools.json, the validator's relay checks, and the setup to-dos of a factory that takes alerts.
Every token, secret and address here is made up.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
CORE = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(CORE / "tests" / "validate"))

import ns  # noqa: E402
from local_relay import LocalRelay  # noqa: E402
from nslib import adapters, records, relay, setup_todos, status  # noqa: E402
from nslib import apply as apply_mod  # noqa: E402
from nslib import validate as v  # noqa: E402
from t6_project import good_spec, write_project  # noqa: E402

NOW = "2026-12-31T02:00:00Z"
VERSION = (CORE / "relay" / "VERSION").read_text().strip()
TOKENS = {"health": "made-up-health-pass", "keys": "made-up-keys-pass", "uptime": "made-up-uptime-pass"}
SENDER_PASS = "made-up-sender-pass"
TABLE = {
    "routes": {r: {"token": f"${{RELAY_{r.upper()}_TOKEN}}"} for r in ("health", "keys", "uptime")},
    "senders": [{"name": "example-watcher", "kind": "uptime", "secret": "${EXAMPLE_WATCHER_SECRET}"}],
    "monitors": [{"monitor": "acme-site", "factory": "acme", "severity": "urgent",
                  "target": "https://example-site.invalid/", "sender": "example-watcher"}],
}
SECRETS = {**{f"RELAY_{r.upper()}_TOKEN": t for r, t in TOKENS.items()}, "EXAMPLE_WATCHER_SECRET": SENDER_PASS}


@pytest.fixture(scope="module")
def local():
    with LocalRelay(TABLE, SECRETS, now=NOW) as r:
        yield r


def nightshift_yaml(root, url, routes=("health", "keys", "uptime"), version=VERSION):
    (root / "nightshift.yaml").write_text(records.dump_yaml(
        {"time_zone": "UTC", "factories": [], "relay": {"version": version, "url": url, "routes": list(routes)}}))


@pytest.fixture
def root(ns_root, local, monkeypatch):
    nightshift_yaml(ns_root, local.url)
    (ns_root / "status").mkdir(exist_ok=True)
    (ns_root / "status" / "tools.json").write_text(json.dumps(
        {"skill": "0.1.0", "written_at": NOW, "tools": [{"name": "code_host", "role": "code_host",
                                                        "last_success_at": None, "last_error_at": None,
                                                        "last_error": None}]}, indent=2) + "\n")
    for r, t in TOKENS.items():
        monkeypatch.setenv(relay.token_name(r), t)
    return ns_root


def run(root, role, *args, now=NOW):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = ns.main(["--root", str(root), "--role", role, "--now", now, *args])
    text = out.getvalue()
    return code, json.loads(text), text


def tools_json(root):
    return json.loads((root / "status" / "tools.json").read_text())


# ---- relay health and relay keys ----------------------------------------------------------------------


def test_health_answers_and_the_orchestrator_fills_the_relay_line(root):
    code, out, text = run(root, "orchestrator", "relay", "health")
    assert code == 0, out
    assert out["version"] == VERSION and out["expected_version"] == VERSION and out["version_matches"] is True
    assert out["store"] == "ok" and out["keys"] == {"open": 0, "closed": 0}
    line = tools_json(root)["relay"]
    assert line["state"] == "up" and isinstance(line["response_ms"], int) and line["checked_at"] == NOW
    assert out["relay"] == line
    assert tools_json(root)["tools"][0]["name"] == "code_host"  # the rest of the file is kept
    for t in TOKENS.values():
        assert t not in text and t not in (root / "status" / "tools.json").read_text()


@pytest.mark.parametrize("role", ["steward", "coder-1"])
def test_another_role_gets_the_same_answer_and_writes_nothing(root, role):
    before = (root / "status" / "tools.json").read_bytes()
    code, out, _ = run(root, role, "relay", "health")
    assert code == 0 and out["relay"]["state"] == "up" and out["version"] == VERSION
    assert (root / "status" / "tools.json").read_bytes() == before


def test_a_version_other_than_the_recorded_one_is_told(root, local):
    nightshift_yaml(root, local.url, version="9.9.9")
    code, out, _ = run(root, "orchestrator", "relay", "health")
    assert code == 0 and out["version_matches"] is False and out["expected_version"] == "9.9.9"


def test_keys_reads_open_and_closed_keys(root, local):
    local.set_time("2026-12-31T02:10:00Z")
    down = {"monitor": "acme-site", "state": "down", "incident": "inc-401", "since": "2026-12-31T02:09:00Z",
            "test": False}
    assert local.post("example-watcher", down, secret=SENDER_PASS)[0] == 200
    code, out, _ = run(root, "orchestrator", "relay", "keys", now="2026-12-31T02:11:00Z")
    assert code == 0, out
    mine = [k for k in out["keys"] if k["monitor"] == "acme-site" and k["incident"] == "inc-401"]
    assert len(mine) == 1 and mine[0]["closed_at"] is None and mine[0]["factory"] == "acme"
    assert any(e["outage"] == mine[0]["id"] for e in out["events"])
    assert tools_json(root)["relay"]["state"] == "up"

    local.set_time("2026-12-31T02:20:00Z")
    assert local.post("example-watcher", {**down, "state": "up"}, secret=SENDER_PASS)[0] == 200
    code, opened, _ = run(root, "orchestrator", "relay", "keys", "--open")
    assert code == 0 and not [k for k in opened["keys"] if k["id"] == mine[0]["id"]]
    code, every, _ = run(root, "orchestrator", "relay", "keys")
    [closed] = [k for k in every["keys"] if k["id"] == mine[0]["id"]]
    assert closed["closed_by"] == "up"


def test_a_missing_token_exits_3_naming_its_variable(root, monkeypatch):
    monkeypatch.delenv("RELAY_KEYS_TOKEN")
    code, out, _ = run(root, "orchestrator", "relay", "keys")
    assert code == 3 and "RELAY_KEYS_TOKEN" in out["error"]["message"]
    assert tools_json(root)["relay"]["state"] == "unknown"


def test_a_refused_token_exits_3_and_the_state_is_unknown(root, monkeypatch):
    monkeypatch.setenv("RELAY_HEALTH_TOKEN", "made-up-wrong-pass")
    code, out, text = run(root, "orchestrator", "relay", "health")
    assert code == 3 and "refused" in out["error"]["message"]
    assert "made-up-wrong-pass" not in text
    assert tools_json(root)["relay"]["state"] == "unknown"


def test_a_relay_that_doesnt_answer_exits_6_and_is_down(root):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # closed again when the block ends: nothing listens there
    nightshift_yaml(root, f"http://127.0.0.1:{port}")
    code, out, _ = run(root, "orchestrator", "relay", "health")
    assert code == 6, out
    assert tools_json(root)["relay"]["state"] == "down"


def test_no_relay_block_unlisted_route_and_plain_http(root, local):
    nightshift_yaml(root, local.url, routes=("health", "uptime"))
    assert run(root, "orchestrator", "relay", "keys")[0] == 3  # the block doesn't list keys
    nightshift_yaml(root, "http://relay.example.invalid")
    assert run(root, "orchestrator", "relay", "health")[0] == 3  # http only to the local relay
    (root / "nightshift.yaml").write_text("time_zone: UTC\nfactories: []\n")
    assert run(root, "orchestrator", "relay", "health")[0] == 4
    assert run(root, "orchestrator", "relay")[0] == 2
    assert run(root, "orchestrator", "relay", "health", "--open")[0] == 2


def test_status_rebuild_and_tool_results_keep_the_relay_line(root):
    assert run(root, "orchestrator", "relay", "health")[0] == 0
    line = tools_json(root)["relay"]
    ctx = SimpleNamespace(root=root, role="orchestrator", run=None, command="status rebuild",
                          now=records.parse_time("2026-12-31T03:00:00Z"))
    assert status.build_tools(ctx, [])["relay"] == line
    status.tool_result(ctx, "code_host", True)
    assert tools_json(root)["relay"] == line and tools_json(root)["tools"][0]["last_success_at"]


# ---- the validator ------------------------------------------------------------------------------------


RELAY_BLOCK = {"version": VERSION, "url": "https://relay.example.invalid", "routes": ["health", "keys", "uptime"]}


@pytest.fixture
def spec():
    s = good_spec()
    s["nightshift"]["relay"] = copy.deepcopy(RELAY_BLOCK)
    s["nightshift"]["services"]["uptime"] = "builtin"
    dev = s["factories"]["dev"]["type"]
    dev["tools"]["relay"] = {"role": "uptime", "via": "relay", "routes": ["health", "keys"], "secret": "network"}
    dev["agents"]["lead"]["tools"] = ["code", "relay:keys"]
    return s


def findings(ns_root, spec):
    out = v.validate(write_project(ns_root, spec))
    return out["findings"], out.get("notes", [])


def test_a_good_relay_block_and_grant_pass(ns_root, spec):
    assert findings(ns_root, spec) == ([], [])


@pytest.mark.parametrize("bad", [
    lambda b: b.update(url="http://relay.example.invalid"),
    lambda b: b.update(routes=["health", "keys"]),           # uptime is missing
    lambda b: b.update(routes=["health", "keys", "uptime", "pager"]),  # not a route the relay has
    lambda b: b.pop("version"),
])
def test_a_bad_relay_block_is_refused(ns_root, spec, bad):
    bad(spec["nightshift"]["relay"])
    found, _ = findings(ns_root, spec)
    assert found and all(f["path"] == "nightshift.yaml" for f in found), found


def test_a_grant_for_a_route_the_relay_lacks_is_refused(ns_root, spec):
    dev = spec["factories"]["dev"]["type"]
    dev["tools"]["relay"]["routes"] = ["health", "keys", "logs"]
    dev["agents"]["lead"]["tools"] = ["code", "relay:logs"]
    found, _ = findings(ns_root, spec)
    assert {f["path"] for f in found} == {"factories/dev/tools.relay", "factories/dev/agents.lead.tools"}
    assert all("logs" in f["message"] and f["rule"] == "roles" for f in found)


def test_a_grant_without_a_relay_block_is_refused(ns_root, spec):
    spec["nightshift"].pop("relay")
    found, _ = findings(ns_root, spec)
    assert any(f["path"] == "factories/dev/agents.lead.tools" and "no relay block" in f["message"] for f in found)


def test_a_host_route_with_no_host_set_up_is_noted(ns_root, spec):
    spec["nightshift"]["relay"]["routes"].append("deploys")
    dev = spec["factories"]["dev"]["type"]
    dev["tools"]["relay"]["routes"].append("deploys")
    dev["agents"]["lead"]["tools"] = ["code", "relay:deploys"]
    found, notes = findings(ns_root, spec)
    assert found == []
    assert sorted(n["path"] for n in notes) == ["factories/dev/agents.lead.tools", "factories/dev/tools.relay"]
    assert all("needs a host set up" in n["message"] and "deploys" in n["message"] for n in notes)


def test_a_host_route_with_a_host_set_up_gets_no_note(ns_root, spec):
    spec["nightshift"]["relay"]["routes"].append("deploys")
    spec["nightshift"].setdefault("services", {})["host"] = "fake"
    dev = spec["factories"]["dev"]["type"]
    dev["tools"]["relay"]["routes"].append("deploys")
    dev["agents"]["lead"]["tools"] = ["code", "relay:deploys"]
    found, notes = findings(ns_root, spec)
    assert found == [] and notes == []


# ---- setup to-dos -------------------------------------------------------------------------------------


@pytest.fixture
def uptime_adapter(tmp_path, monkeypatch):
    """A made-up uptime adapter whose manifest says whether it notifies the owner."""
    def install(notifies_owner, checks_by="relay"):
        folder = tmp_path / "adapters" / "uptime" / "builtin"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "adapter.yaml").write_text(  # a manifest alone, like the builtin adapter: no adapter.py
            "adapter: builtin\nrole: uptime\nversion: 0.1.0\nsummary: made up\n"
            "operations: [list_checks, check_state]\ncapabilities:\n  incident_id: true\n  recovered_event: true\n"
            f"  notifies_owner: {str(notifies_owner).lower()}\n  reached_via: relay\n  checks_by: {checks_by}\n")
        real = adapters.search_dirs
        monkeypatch.setattr(adapters, "search_dirs", lambda role: [tmp_path / "adapters" / role, *real(role)])
    return install


@pytest.fixture
def alert_project(ns_root, spec):
    dev = spec["factories"]["dev"]["type"]
    dev["triggers"].append({"kind": "alert", "source": "uptime"})
    dev["targets"] = [{"name": "site", "kind": "site", "url": "https://example-site.invalid"}]
    return write_project(ns_root, spec)


def ctx(root):
    return SimpleNamespace(root=Path(root), role="orchestrator", run=None, command="setup todos",
                           now=records.parse_time(NOW))


def topics(root, factory="dev"):
    return {t["step"]: t for t in setup_todos.todos(ctx(root), factory)["todos"]}


def test_a_factory_that_takes_alerts_gets_the_route_table_row_to_do(alert_project, uptime_adapter):
    uptime_adapter(notifies_owner=True)
    todo = topics(alert_project)
    row = todo["relay-route-row"]
    assert row["topic"] == "setup:dev:relay-route-row"
    assert "Add the route-table rows for dev in the relay, then redeploy" in row["text"]
    pasted = records.parse_yaml(row["text"].split("under monitors:\n", 1)[1])
    assert pasted == [{"monitor": "dev-site", "factory": "dev", "severity": "urgent",
                       "target": "https://example-site.invalid", "check": {"expect_status": 200, "timeout_ms": 10000}}]
    assert "outside-watcher" not in todo  # this adapter notifies the owner itself


def test_an_adapter_that_doesnt_notify_the_owner_adds_the_outside_watcher(alert_project, uptime_adapter):
    uptime_adapter(notifies_owner=False)
    watcher = topics(alert_project)["outside-watcher"]
    assert "https://example-site.invalid" in watcher["text"]
    assert "https://relay.example.invalid/health" in watcher["text"]
    assert watcher["topic"] == "setup:dev:outside-watcher"


def test_an_outside_services_row_names_its_sender(alert_project, uptime_adapter):
    uptime_adapter(notifies_owner=True, checks_by="service")
    [row] = setup_todos.relay_rows(alert_project, "dev")
    assert row["sender"] == "builtin" and "check" not in row


def test_a_factory_without_an_alert_trigger_gets_neither(ns_root, spec, uptime_adapter):
    uptime_adapter(notifies_owner=False)
    root = write_project(ns_root, spec)
    todo = topics(root)
    assert "relay-route-row" not in todo and "outside-watcher" not in todo
    assert setup_todos.relay_rows(root, "dev") == []


def test_ending_or_removing_the_factory_asks_for_the_rows_to_go(alert_project, uptime_adapter):
    uptime_adapter(notifies_owner=True)
    from nslib import effective as eff
    rules = eff.effective(alert_project, "dev")[0]
    rows = [o for o in apply_mod._outside(ctx(alert_project), "dev", rules) if o["service"] == "relay"]
    assert rows == [{"kind": "service-row", "service": "relay", "ref": None,
                     "what": "Remove the route-table rows for dev (dev-site) from the relay, then redeploy it"}]
    # /factory remove turns every raised setup to-do into an undo to-do, this one included.
    assert "relay-route-row" in topics(alert_project)


def test_a_manifest_only_uptime_adapter_counts_as_installed(alert_project, uptime_adapter):
    # The builtin adapter has no adapter.py (its checks run in the relay): no "isn't in this skill version" to-do.
    uptime_adapter(notifies_owner=False)
    assert "adapter-builtin" not in topics(alert_project)


# ---- redirects ----------------------------------------------------------------------------------------


@contextlib.contextmanager
def _server(handler_cls):
    import http.server
    import threading
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield srv, f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_redirect_is_never_followed_and_the_token_stays_with_the_relay(root):
    """A relay address that answers 302 to another address: ns.py refuses (exit 3), naming the status but
    not the address or the token, and nothing reaches the second address."""
    import http.server
    seen = []

    class Second(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append({"path": self.path, "authorization": self.headers.get("Authorization")})
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok": true, "version": "0.0.0", "keys": []}')

        def log_message(self, *a):
            pass

    with _server(Second) as (_, second_url):
        class First(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", second_url + self.path)
                self.end_headers()

            def log_message(self, *a):
                pass

        with _server(First) as (_, first_url):
            nightshift_yaml(root, first_url)
            for route in ("health", "keys"):
                code, out, text = run(root, "orchestrator", "relay", route)
                assert code == 3, out
                assert "302" in out["error"]["message"] and "redirect" in out["error"]["message"]
                assert second_url not in text and TOKENS[route] not in text
                assert tools_json(root)["relay"]["state"] == "unknown"
                assert second_url not in (root / "status" / "tools.json").read_text()
    assert seen == []  # the token never reached the second address
