"""S3 T1: the end block and the remove record in change.json, and the end-check contract.

The examples validate with the jsonschema package (docs/formats.md, "Checking a record"), the cases
the schema must refuse are refused, and docs/cli.md and docs/formats.md describe them.
"""
import copy
import json
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
END_FIELDS = {"factory", "condition_met", "tasks", "requests", "effects", "schedules", "tools", "outside", "docs",
              "announcements", "agents"}


def change_validator():
    schemas = [json.loads(p.read_text()) for p in SCHEMAS.glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / "change.json").read_text())
    jsonschema.Draft202012Validator.check_schema(s)
    return jsonschema.Draft202012Validator(s, registry=registry), s


@pytest.fixture(scope="module")
def schema():
    return change_validator()


def example(s, key):
    return copy.deepcopy(next(e for e in s["examples"] if key in e))


def refused(v, record):
    return not v.is_valid(record)


def test_every_example_validates(schema):
    v, s = schema
    for ex in s["examples"]:
        v.validate(ex)


def test_end_example_fills_every_field(schema):
    v, s = schema
    end = example(s, "end")["end"]
    assert set(end) == END_FIELDS == set(s["$defs"]["end"]["required"])
    for field in END_FIELDS - {"factory", "condition_met"}:
        assert end[field], f"the example leaves {field} empty"


def test_remove_example_covers_every_factory_and_the_steward(schema):
    v, s = schema
    rec = example(s, "remove")
    assert rec["factory"] is None and rec["class"] == "loosen"
    assert len(rec["remove"]["ends"]) >= 2 and "steward" in rec["remove"]["agents"]
    assert rec["remove"]["schedules"] and rec["remove"]["todos"]


@pytest.mark.parametrize("field", sorted(END_FIELDS))
def test_end_without_a_field_is_refused(schema, field):
    v, s = schema
    rec = example(s, "end")
    del rec["end"][field]
    assert refused(v, rec)


def test_end_as_a_tightening_needs_its_condition_met(schema):
    v, s = schema
    rec = example(s, "end")
    rec["end"]["condition_met"]["met"] = False
    assert refused(v, rec)
    rec["end"]["condition_met"] = None
    assert refused(v, rec)
    rec["class"] = "loosen"  # the owner's approval: fine with no condition
    v.validate(rec)


def test_remove_always_needs_the_owners_approval(schema):
    v, s = schema
    rec = example(s, "remove")
    rec["class"] = "tighten"
    assert refused(v, rec)


def test_remove_is_project_level(schema):
    v, s = schema
    rec = example(s, "remove")
    rec["factory"] = "launch"
    assert refused(v, rec)


def test_one_change_is_not_both_end_and_remove(schema):
    v, s = schema
    rec = example(s, "remove")
    rec["end"] = example(s, "end")["end"]
    assert refused(v, rec)


@pytest.mark.parametrize("path, value", [
    (("tasks", 0, "to"), "Content Team"),             # not a factory name or close
    (("effects", 0, "to"), "Dev Lead"),               # a factory name or orchestrator
    (("requests", 0, "kind"), "maybe"),
    (("requests", 0, "number"), "L-4"),
    (("outside", 0, "kind"), "email"),
    (("docs", 0, "action"), "delete"),                # never deleted: handed over or archived
    (("condition_met", "ends_when"), "never"),
])
def test_bad_values_are_refused(schema, path, value):
    v, s = schema
    rec = example(s, "end")
    node = rec["end"]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    assert refused(v, rec)


def test_a_hand_over_names_its_owner(schema):
    v, s = schema
    rec = example(s, "end")
    rec["end"]["docs"][0]["to"] = None
    assert refused(v, rec)


def test_a_remove_end_block_is_checked_too(schema):
    v, s = schema
    rec = example(s, "remove")
    del rec["remove"]["ends"][0]["tasks"]
    assert refused(v, rec)


def test_cli_lists_end_check_and_the_end_and_remove_changes():
    cli = (ROOT / "docs" / "cli.md").read_text()
    assert "`factory end-check NAME`" in cli
    assert "`/factory <name> end`" in cli and "`/factory remove`" in cli
    assert "exit 9 until" not in cli.lower().split("`factory end-check name`")[1].split("###")[0]
    assert "| `factory end-check` | `nslib.endcheck` |" in cli


def test_formats_describes_the_end_and_remove_blocks():
    fm = (ROOT / "docs" / "formats.md").read_text()
    section = fm.split("## Ending a factory")[1].split("\n## ")[0]
    for field in END_FIELDS:
        assert f"`{field}`" in section, field
    assert "approved to-dos" in section.lower() and "always needs the owner's approval" in section
