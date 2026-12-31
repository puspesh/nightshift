"""calendar T1: the calendar role's contract (calendar v1, acceptance check 1).

docs/adapters.md describes the role, its manifest schema accepts the example manifest
(tests/config/test_schemas.py) and refuses what the role rules out, the entry schema's examples
and the template's filled example validate, docs/formats.md lists the record once, and
`service_role` holds `calendar`. Nothing here builds the adapter or the commands.
"""
import json
import re
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")
yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
TEMPLATE = ROOT / "skill" / "nightshift-core" / "templates" / "records" / "calendar-entry.md"
OPS = ["list", "get", "add", "update", "cancel"]
PATH = "factories/<factory>/calendars/<calendar folder>/<yyyy-mm>/<id>.md"
WRITER = "the lead of the area whose scope holds the calendar"


def registry():
    files = list((ROOT / "schemas").rglob("*.json")) + [ROOT / "registry" / "effect.schema.json"]
    docs = [json.loads(p.read_text()) for p in files]
    return referencing.Registry().with_resources(
        [(d["$id"], referencing.Resource.from_contents(d)) for d in docs if "$id" in d])


def validator(rel):
    schema = json.loads((ROOT / "schemas" / rel).read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator({"$ref": schema["$id"]}, registry=registry()), schema


def section(text, heading):
    return text.split(heading + "\n", 1)[1].split("\n## ", 1)[0]


def manifest(**caps):
    return {"adapter": "example-calendar", "role": "calendar", "version": "0.1.0", "summary": "An example.",
            "operations": list(OPS),
            "capabilities": {"lives_in": "project_files", "shared": False, "timezones": True,
                             "reached_via": "files", **caps}}


# --------------------------------------------------------------------------
# The role in docs/adapters.md and its manifest


def test_adapters_md_has_the_calendar_section():
    text = (DOCS / "adapters.md").read_text()
    assert "`calendar`" in text.split("\n\n", 2)[1]  # named with the other roles
    sec = section(text, "## calendar")
    for op in OPS:
        assert f"| `{op}` |" in sec, op
    for cap in ("`lives_in`", "`shared`", "`timezones`", "`reached_via`"):
        assert cap in sec, cap
    assert "every write to a shared calendar is refused (exit 3)" in sec
    assert "Nothing is ever deleted" in sec


def test_the_manifest_schema_takes_the_example_and_refuses_what_the_role_rules_out():
    v, schema = validator("adapters/calendar.schema.json")
    assert schema["properties"]["operations"]["items"]["enum"] == OPS
    v.validate(manifest())
    v.validate(manifest(lives_in="outside", shared=True, reached_via="api"))
    bad = [
        {**manifest(), "operations": ["list", "get", "add", "update"]},  # every operation is required
        manifest(lives_in="repo"),
        manifest(shared="no"),
        manifest(reached_via="cli"),
        {**manifest(), "role": "task_store"},
    ]
    for m in bad:
        assert list(v.iter_errors(m)), m
    m = manifest()
    del m["capabilities"]["shared"]
    assert list(v.iter_errors(m))


def test_calendar_is_a_service_role():
    common = json.loads((ROOT / "schemas" / "config" / "common.schema.json").read_text())
    assert "calendar" in common["$defs"]["service_role"]["enum"]


# --------------------------------------------------------------------------
# The entry record


def test_entry_examples_validate_and_name_path_and_writer():
    v, schema = validator("records/calendar-entry.json")
    assert (schema["x-path"], schema["x-writer"]) == (PATH, WRITER)
    assert len(schema["examples"]) >= 2
    for ex in schema["examples"]:
        v.validate(ex)
    starts = {len(ex["start"]) for ex in schema["examples"]}
    assert 10 in starts and any(n > 10 for n in starts)  # a date and a timestamp with an offset


def test_the_templates_filled_example_validates():
    v, _ = validator("records/calendar-entry.json")
    block = re.search(r"## Example\n.*?```yaml\n(.*?)```", TEMPLATE.read_text(), re.S).group(1)
    v.validate(yaml.safe_load(block))


@pytest.mark.parametrize("change", [
    {"status": "deleted"},
    {"start": "2027-03-02T15:00:00"},  # a timestamp needs its offset
    {"start": "March 2"},
    {"end": "2027-03"},
    {"refs": "spring-launch/v1/T3"},
    {"updated_by": "Content Lead"},
    {"title": ""},
])
def test_the_entry_schema_refuses_bad_values(change):
    v, schema = validator("records/calendar-entry.json")
    assert list(v.iter_errors({**schema["examples"][0], **change})), change


@pytest.mark.parametrize("field", ["id", "calendar", "title", "start", "status", "refs", "updated_by", "updated_at"])
def test_the_entry_schema_requires(field):
    v, schema = validator("records/calendar-entry.json")
    entry = dict(schema["examples"][0])
    del entry[field]
    assert list(v.iter_errors(entry)), field


def test_end_is_optional():
    v, schema = validator("records/calendar-entry.json")
    entry = dict(schema["examples"][0])
    del entry["end"]
    v.validate(entry)


# --------------------------------------------------------------------------
# docs/formats.md lists it once


def test_formats_md_lists_the_record_once_with_path_writer_and_folder_rule():
    text = (DOCS / "formats.md").read_text()
    rows = [line for line in text.splitlines() if line.startswith("| Calendar entry |")]
    assert len(rows) == 1
    row = rows[0]
    assert f"`{PATH}`" in row and WRITER in row and "`calendar-entry.json`" in row
    assert '"Content calendar" becomes `content-calendar`' in row
    assert "refused" in row
    assert text.count("calendar-entry.json") == 1
