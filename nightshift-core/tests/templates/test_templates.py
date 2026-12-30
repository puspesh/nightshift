"""Record templates (T9) stay in step with the record schemas (T2).

Every markdown record has a template in skill/nightshift-core/templates/records/<schema name>.md.
Its front matter lists exactly the schema's fields, and its "required" comments match the
schema's required lists, so a template can never drift from the authority.
"""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
TEMPLATES = ROOT / "skill" / "nightshift-core" / "templates" / "records"
ACTIONS = ROOT / "skill" / "nightshift-core" / "actions.md"

# Written only by ns.py (status rebuild, agents set), so they need no template.
GENERATED = {"agents", "schedules", "tools", "waiting"}
NOT_A_RECORD = {"common"}
EMPTY = {"null", "[]", "{}", "false", ""}

KEY = re.compile(r"^([a-z_]+):(.*)$")


def schema(name):
    return json.loads((SCHEMAS / f"{name}.json").read_text())


def base():
    return schema("common")["$defs"]["base"]


def front_matter(path):
    text = path.read_text()
    assert text.startswith("---\n"), f"{path.name}: no front matter"
    block = text.split("---\n")[1]
    fields, last_comment = {}, None
    for line in block.splitlines():
        if line.startswith("#"):
            last_comment = line[1:].strip()
            continue
        m = KEY.match(line)
        if not m:
            continue  # nested lines of a block map
        value, _, comment = m.group(2).partition(" # ")
        comment = comment.strip() or (last_comment or "")
        fields[m.group(1)] = (value.strip(), comment)
        last_comment = None
    return fields


def conditional_required(s):
    found = set()
    for part in s.get("allOf", []):
        for branch in ("then", "else"):
            b = part.get(branch, {})
            found.update(b.get("required", []))
            for alt in b.get("oneOf", []):
                found.update(alt.get("required", []))
    return found


RECORDS = sorted(p.stem for p in SCHEMAS.glob("*.json") if p.stem not in GENERATED | NOT_A_RECORD)


def test_one_template_per_record():
    templates = {p.stem for p in TEMPLATES.glob("*.md")}
    assert templates == set(RECORDS)


@pytest.mark.parametrize("name", RECORDS)
def test_fields_match_schema(name):
    s = schema(name)
    expected = set(s.get("properties", {})) | set(base()["properties"])
    assert set(front_matter(TEMPLATES / f"{name}.md")) == expected


@pytest.mark.parametrize("name", RECORDS)
def test_required_markers_match_schema(name):
    s = schema(name)
    always = set(s.get("required", [])) | set(base()["required"])
    conditional = conditional_required(s)
    for field, (value, comment) in front_matter(TEMPLATES / f"{name}.md").items():
        assert value in EMPTY, f"{name}.{field}: template values stay empty, got {value!r}"
        marker = comment.split(";")[0].strip()
        if field in always:
            assert marker == "required", f"{name}.{field}: schema requires it, template says {comment!r}"
        elif marker.startswith("required"):
            assert field in conditional, f"{name}.{field}: marked {marker!r}, schema never requires it"
        if field in conditional and field not in always:
            assert marker.startswith("required "), f"{name}.{field}: schema requires it sometimes, template says {comment!r}"


def test_actions_name_existing_templates():
    text = ACTIONS.read_text()
    named = set(re.findall(r"templates/records/([a-z-]+)\.md", text))
    assert named, "actions.md names no templates"
    assert named <= set(RECORDS), named - set(RECORDS)
