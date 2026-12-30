"""S1 T1: the announcement and ack records, the announcement ledger kind and the announce contract.

The examples validate with the jsonschema package (docs/formats.md, "Checking a record"), and the
cases the schemas must refuse are refused. docs/cli.md lists every announce subcommand.
"""
import copy
import json
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
BASE = "https://schemas.nightshift.invalid/records/"


def validator(name):
    schemas = [json.loads(p.read_text()) for p in SCHEMAS.glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas]
    )
    s = json.loads((SCHEMAS / f"{name}.json").read_text())
    jsonschema.Draft202012Validator.check_schema(s)
    return jsonschema.Draft202012Validator(s, registry=registry), s


@pytest.mark.parametrize("name", ["announcement", "ack"])
def test_new_schema_has_valid_example(name):
    v, s = validator(name)
    assert s["examples"], f"{name}: no example"
    for ex in s["examples"]:
        v.validate(ex)


def announcement_events():
    v, s = validator("ledger-event")
    return v, [e for e in s["examples"] if e["kind"] == "announcement"]


def test_ledger_has_announcement_kind_and_example():
    v, events = announcement_events()
    _, s = validator("ledger-event")
    assert "announcement" in s["properties"]["kind"]["enum"]
    assert set(s["properties"]["action"]["enum"]) >= {"sent", "resent", "ended"}
    (branch,) = [p for p in s["allOf"] if p.get("if", {}).get("properties", {}).get("kind", {}).get("const") == "announcement"]
    assert set(branch["then"]["properties"]["action"]["enum"]) == {"sent", "resent", "ended"}
    assert events
    for e in events:
        v.validate(e)


@pytest.mark.parametrize("action", ["sent", "resent", "ended"])
def test_each_action_validates(action):
    v, events = announcement_events()
    e = dict(events[0], action=action)
    v.validate(e)


@pytest.mark.parametrize(
    "change",
    [
        {"action": "renewed"},  # not an action
        {"action": None},
        {"announcement": "not-an-id"},
    ],
)
def test_bad_announcement_event_refused(change):
    v, events = announcement_events()
    e = {**events[0], **change}
    assert not v.is_valid(e)


@pytest.mark.parametrize("field", ["action", "announcement"])
def test_announcement_event_needs_field(field):
    v, events = announcement_events()
    e = dict(events[0])
    del e[field]
    assert not v.is_valid(e)


@pytest.mark.parametrize(
    "change",
    [
        {"audience": "everyone"},
        {"audience": "factory:"},
        {"audience": "team:website"},
        {"urgency": "now"},
        {"holds": ["Merge PR"]},
        {"renews": "x"},
        {"sent_at": "2026-12-30 10:15"},
    ],
)
def test_bad_announcement_refused(change):
    v, s = validator("announcement")
    assert not v.is_valid({**s["examples"][0], **change})


@pytest.mark.parametrize("field", ["id", "role", "audience", "text", "why", "urgency", "sent_at", "expires_at", "request"])
def test_announcement_needs_field(field):
    v, s = validator("announcement")
    ex = copy.deepcopy(s["examples"][0])
    del ex[field]
    assert not v.is_valid(ex)


@pytest.mark.parametrize("audience", ["all", "factory:website", "role:coder-1"])
def test_audiences(audience):
    v, s = validator("announcement")
    v.validate({**s["examples"][0], "audience": audience})


@pytest.mark.parametrize("field", ["thread", "role", "read_at"])
def test_ack_needs_field(field):
    v, s = validator("ack")
    ex = dict(s["examples"][0])
    del ex[field]
    assert not v.is_valid(ex)


def test_ack_thread_is_a_thread_id_or_the_orchestrator_role_name():
    v, s = validator("ack")
    assert {ex["thread"] for ex in s["examples"]} >= {"orchestrator"}
    assert not v.is_valid({**s["examples"][0], "thread": "Not A Thread"})
    assert "lead_number" not in s["properties"]


def test_ack_files_are_named_by_thread():
    _, s = validator("ack")
    assert s["x-path"].endswith("/acks/<thread>.md")
    formats = (ROOT / "docs" / "formats.md").read_text()
    assert "`announcements/<id>/acks/<thread>.md`" in formats
    assert "<role>-<lead number>" not in formats


def test_freeze_names_types_only():
    _, s = validator("announcement")
    assert "holds_in_incident" not in s["properties"]
    for doc in ["docs/formats.md", "docs/cli.md", "skill/nightshift-core/templates/records/announcement.md"]:
        text = (ROOT / doc).read_text()
        assert "holds_in_incident" not in text and "holds-in-incident" not in text, doc


def test_cli_lists_every_announce_subcommand():
    cli = (ROOT / "docs" / "cli.md").read_text()
    section = cli.split("### announce (S1)")[1].split("\n### ")[0]
    for sub in ["send", "list", "ack", "due", "resent", "end"]:
        assert f"`announce {sub}" in section, sub
    for code in ["Exit 1", "Exit 2", "Exit 3", "Exit 4"]:
        assert code in section, code
    assert "`frozen`" in section and "`held`" not in section
    assert "| `announce` | `nslib.announce` |" in cli
    stage2 = cli.split("### Stage 2 (exit 9 in the core)")[1]
    assert "announce" not in stage2
