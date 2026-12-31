"""Record templates (T9) stay in step with the record schemas (T2).

Every record has a template in skill/nightshift-core/templates/records/<schema name>.md
(or .json for a JSON record, status.json). It lists exactly the schema's fields, and a markdown
template's "required" comments match the schema's required lists, so a template can never
drift from the authority. Every ns.py command actions.md names exists in docs/cli.md.
"""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
TEMPLATES = ROOT / "skill" / "nightshift-core" / "templates" / "records"
ACTIONS = ROOT / "skill" / "nightshift-core" / "actions.md"
CLI = ROOT / "docs" / "cli.md"

# Written only by ns.py (status rebuild, agents set, report daily and weekly, lessons draft) or by the relay,
# so they need no template.
GENERATED = {"agents", "flow", "page", "releases", "schedules", "tools", "waiting", "daily-report", "weekly-review", "seen",
             "relay-event"}
NOT_A_RECORD = {"common"}
JSON_RECORDS = {"status"}  # status.json is plain JSON, so its template is a JSON skeleton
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
MD_RECORDS = [r for r in RECORDS if r not in JSON_RECORDS]


def template(name):
    return TEMPLATES / (f"{name}.json" if name in JSON_RECORDS else f"{name}.md")


def template_fields(name):
    if name in JSON_RECORDS:
        data = json.loads(template(name).read_text())
        assert all(v in (None, [], {}, False) for v in data.values()), f"{name}: values stay empty"
        return set(data)
    return set(front_matter(template(name)))


def test_one_template_per_record():
    templates = {p.name for p in TEMPLATES.iterdir()}
    assert templates == {template(r).name for r in RECORDS}


@pytest.mark.parametrize("name", RECORDS)
def test_fields_match_schema(name):
    s = schema(name)
    expected = set(s.get("properties", {})) | set(base()["properties"])
    assert template_fields(name) == expected


@pytest.mark.parametrize("name", MD_RECORDS)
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
    named = set(re.findall(r"templates/records/([a-z-]+\.(?:md|json))", text))
    assert named, "actions.md names no templates"
    assert named <= {template(r).name for r in RECORDS}, named - {template(r).name for r in RECORDS}


# Decided by the orchestrator and being added to docs/cli.md by T4; allowed by name until it merges.
PENDING_IN_CLI = {"record append", "status write"}


def cli_commands():
    """Top-level commands from cli.md's command-to-module table."""
    text = CLI.read_text()
    table = text.split("| Command | Module | Built by |")[1].split("\n\n")[0]
    return {c for row in table.splitlines()[2:] for c in re.findall(r"`([a-z-]+)`", row.split("|")[1])}


def test_actions_commands_exist_in_cli():
    top = cli_commands()
    cli = CLI.read_text()
    used = []
    for span in re.findall(r"`([^`]+)`", ACTIONS.read_text()):
        words = span.split()
        if words and words[0] == "ns.py":
            words = words[1:]
        if not words or words[0] not in top:
            continue
        sub = [w for w in words[1:2] if re.fullmatch(r"[a-z-]+", w)]
        used.append(" ".join(words[:1] + sub))
    assert used, "actions.md names no ns.py commands"
    missing = sorted({c for c in used if c not in cli and c not in PENDING_IN_CLI})
    assert not missing, f"commands not in docs/cli.md: {missing}"
