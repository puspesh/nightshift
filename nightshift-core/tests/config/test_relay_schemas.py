"""relay T1: the relay's contract (relay v1, acceptance check 1).

The route table and the stored events and keys have schemas that take the valid examples and refuse
free text, an unknown route, a route without its token name and a bad severity. docs/adapters.md
describes the relay and the builtin uptime adapter once, docs/formats.md the stored events, and
nothing names a platform. No relay code is here (T2).
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]  # nightshift-core/
DOCS = ROOT / "docs"
FILES = [ROOT / "schemas/config/relay-routes.schema.json", ROOT / "schemas/records/relay-event.json",
         ROOT / "schemas/adapters/uptime.schema.json"]
PLATFORMS = re.compile(r"(?i)cloudflare|vercel|netlify|aws|lambda|durable object|uptimerobot|better ?stack|pingdom")


def registry():
    files = list((ROOT / "schemas").rglob("*.json")) + [ROOT / "registry" / "effect.schema.json"]
    docs = [json.loads(p.read_text()) for p in files]
    return referencing.Registry().with_resources(
        [(d["$id"], referencing.Resource.from_contents(d)) for d in docs if "$id" in d])


def validator(rel, pointer=""):
    schema = json.loads((ROOT / "schemas" / rel).read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator({"$ref": schema["$id"] + pointer}, registry=registry())


def errors(v, doc):
    return list(v.iter_errors(doc))


ROUTES = {
    "routes": {"health": {"token": "${RELAY_HEALTH_TOKEN}"}, "keys": {"token": "${RELAY_KEYS_TOKEN}"},
               "uptime": {"token": "${RELAY_UPTIME_TOKEN}"}, "status": {"token": "${RELAY_STATUS_TOKEN}"}},
    "senders": [{"name": "example-watcher", "kind": "uptime", "secret": "${WATCHER_SHARED_SECRET}"}],
    "monitors": [
        {"monitor": "example-site-home", "factory": "example-site", "severity": "urgent",
         "target": "https://example.invalid/", "check": {"expect_status": 200, "timeout_ms": 5000}},
        {"monitor": "example-site-api", "factory": "example-site", "severity": "normal",
         "target": "https://api.example.invalid/health", "sender": "example-watcher"},
    ],
}

KEY = {"id": "example-site-home:relay-20261231T020000Z", "monitor": "example-site-home", "factory": "example-site",
       "severity": "urgent", "incident": "relay-20261231T020000Z", "opened_at": "2026-12-31T02:00:05Z",
       "closed_at": None, "closed_by": None, "last_still_down_at": "2026-12-31T02:05:05Z",
       "events": ["ev-20261231T020000Z-0001"], "test": False}

BUILTIN = {"adapter": "builtin", "role": "uptime", "version": "0.1.0",
           "summary": "Checks inside the relay, on its timer.", "operations": ["list_checks", "check_state"],
           "capabilities": {"incident_id": True, "recovered_event": True, "retries_on_error": False,
                            "notifies_owner": False, "reached_via": "relay", "checks_by": "relay"}}


# --- route table ----------------------------------------------------------------------------------

def test_the_route_table_takes_a_valid_table():
    assert errors(validator("config/relay-routes.schema.json"), ROUTES) == []


def test_an_unknown_route_is_refused():
    bad = copy.deepcopy(ROUTES)
    bad["routes"]["shell"] = {"token": "${RELAY_SHELL_TOKEN}"}
    assert errors(validator("config/relay-routes.schema.json"), bad)


@pytest.mark.parametrize("route", [  # a value, not a ${NAME} reference, is refused too
    {}, {"token": ""}, {"token": "not a name"}, {"token": "${RELAY_KEYS_TOKEN}", "value": "x"}, {"token": "relay_keys_token"}])
def test_a_route_without_its_token_name_is_refused(route):
    bad = copy.deepcopy(ROUTES)
    bad["routes"]["keys"] = route
    assert errors(validator("config/relay-routes.schema.json"), bad)


def test_the_built_routes_are_required():
    bad = copy.deepcopy(ROUTES)
    del bad["routes"]["health"]
    assert errors(validator("config/relay-routes.schema.json"), bad)


@pytest.mark.parametrize("severity", ["critical", "URGENT", "", None])
def test_a_bad_severity_is_refused(severity):
    bad = copy.deepcopy(ROUTES)
    bad["monitors"][0]["severity"] = severity
    assert errors(validator("config/relay-routes.schema.json"), bad)


@pytest.mark.parametrize("change", [
    {"target": "http://example.invalid/"},
    {"check": {"expect_status": 200}},
    {"check": {"expect_status": 700, "timeout_ms": 5000}},
    {"note": "check this one often"},
])
def test_a_bad_monitor_row_is_refused(change):
    bad = copy.deepcopy(ROUTES)
    bad["monitors"][0].update(change)
    assert errors(validator("config/relay-routes.schema.json"), bad)


# --- stored events and keys -----------------------------------------------------------------------

def test_the_event_examples_and_a_key_are_valid():
    v = validator("records/relay-event.json")
    examples = json.loads((ROOT / "schemas/records/relay-event.json").read_text())["examples"]
    assert {e["kind"] for e in examples} == {"down", "deploy"} and any(e["test"] for e in examples)
    for e in examples:
        assert errors(v, e) == []
    assert errors(validator("records/relay-event.json", "#/$defs/key"), KEY) == []
    closed = dict(KEY, closed_at="2027-01-01T02:00:05Z", closed_by="timeout")
    assert errors(validator("records/relay-event.json", "#/$defs/key"), closed) == []


EVENT = json.loads((ROOT / "schemas/records/relay-event.json").read_text())["examples"][0]
DEPLOY = json.loads((ROOT / "schemas/records/relay-event.json").read_text())["examples"][1]


@pytest.mark.parametrize("change", [
    {"message": "Site is down: the database is full"},        # a free-text field
    {"monitor": "Example site home page"},                    # free text in an id
    {"incident": "see https://example.invalid/incident 42"},
    {"outage": "down since this morning"},
])
def test_free_text_is_refused(change):
    assert errors(validator("records/relay-event.json"), {**EVENT, **change})


@pytest.mark.parametrize("change", [
    {"state": "building"},           # an in-between state is never stored
    {"environment": "preview"},      # only production deploys are kept
    {"monitor": "example-site-home"},
])
def test_only_final_production_deploys(change):
    assert errors(validator("records/relay-event.json"), {**DEPLOY, **change})


@pytest.mark.parametrize("change", [{"severity": "critical"}, {"kind": "alert"}, {"test": "yes"}])
def test_a_bad_event_value_is_refused(change):
    assert errors(validator("records/relay-event.json"), {**EVENT, **change})


def test_an_uptime_event_needs_its_key_fields():
    for field in ("monitor", "incident", "since", "outage", "factory", "severity"):
        assert errors(validator("records/relay-event.json"), {k: v for k, v in EVENT.items() if k != field}), field


def test_a_key_refuses_a_bad_close():
    v = validator("records/relay-event.json", "#/$defs/key")
    assert errors(v, dict(KEY, closed_by="resolved"))
    assert errors(v, dict(KEY, note="fixed by hand"))


# --- the builtin uptime manifest --------------------------------------------------------------------

def test_the_builtin_manifest_validates():
    v = jsonschema.Draft202012Validator({"$ref": "https://schemas.nightshift.invalid/schemas/adapters/uptime.schema.json"},
                                        registry=registry())
    assert errors(v, BUILTIN) == []
    assert errors(v, {**BUILTIN, "capabilities": {**BUILTIN["capabilities"], "checks_by": "owner"}})


# --- docs -----------------------------------------------------------------------------------------

def section(text, heading):
    return text.split(heading + "\n", 1)[1].split("\n## ", 1)[0]


def test_adapters_md_describes_the_relay_once():
    text = (DOCS / "adapters.md").read_text()
    assert text.count("\n## relay\n") == 1
    relay = section(text, "## relay")
    for route in ("health", "keys", "uptime", "status", "deploys", "logs", "rollback", "promote"):
        assert f"`{route}`" in relay, route
    assert "not built" not in relay  # the host routes are built (plan host v1)
    for words in ("the host routes (S15), built", "constant time", "never free text", "24 hours", "every 5 minutes",
                  "`test: true`", "read-after-write and compare-and-set on one key", "cold starts",
                  "keyed by deployment id", "route's own token"):
        assert words in relay, words


def test_adapters_md_describes_the_builtin_adapter_once():
    text = (DOCS / "adapters.md").read_text()
    assert text.count("**The `builtin` adapter**") == 1
    uptime = section(text, "## uptime")
    for words in ("Two failures in a row open a key", "two passes in a row close it", "slower than `timeout_ms`",
                  "`check_state` read through the relay", "`notifies_owner: false`", "outside watcher"):
        assert words in uptime, words


def test_formats_md_describes_the_stored_events():
    text = (DOCS / "formats.md").read_text()
    assert text.count("\n## Relay events and keys\n") == 1
    part = section(text, "## Relay events and keys")
    for field in ("`kind`", "`received_at`", "`test`", "`monitor`", "`incident`", "`since`", "`deploy`",
                  "`opened_at`", "`closed_by`", "`last_still_down_at`"):
        assert field in part, field
    assert "| Relay event, relay key |" in text and "`relay-event.json`" in text


def test_no_platform_is_named():
    for p in FILES + [Path(__file__)]:
        text = p.read_text()
        if p == Path(__file__):
            text = text.replace(PLATFORMS.pattern, "")
        assert not PLATFORMS.search(text), p.name
    adapters = (DOCS / "adapters.md").read_text()
    assert not PLATFORMS.search(section(adapters, "## relay") + section(adapters, "## uptime"))
    assert not PLATFORMS.search(section((DOCS / "formats.md").read_text(), "## Relay events and keys"))
