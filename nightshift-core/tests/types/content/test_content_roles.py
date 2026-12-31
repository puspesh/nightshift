"""content-type T2 (S12, acceptance check 2): the content type's three role files.

Each is a valid role record that extends the core's generic role of its kind and adds only its own lines,
cites only commands, steps and principles that exist, and principles.md lists C1 to C5. Made-up values only.
"""
import json
import re
from pathlib import Path

import pytest

from nslib import validate as v

yaml = pytest.importorskip("yaml")
jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

CORE = Path(__file__).resolve().parents[3]
TYPE = CORE / "types" / "content"
ROLES = CORE / "skill" / "nightshift-core" / "roles"
TYPE_ROLES = sorted((TYPE / "roles").glob("*.md"))
LISTS = ["inputs", "tools", "checks", "may_decide", "asks_when", "reports"]
BASE = "https://schemas.nightshift.invalid/"


def schema_validator(ref):
    schemas = [json.loads(p.read_text()) for p in sorted((CORE / "schemas").rglob("*.json"))]
    reg = referencing.Registry().with_resources(
        (s["$id"], referencing.Resource.from_contents(s)) for s in schemas if "$id" in s)
    return jsonschema.Draft202012Validator({"$ref": ref}, registry=reg)


def split(path):
    _, fm, body = path.read_text().split("---\n", 2)
    return yaml.safe_load(fm), body


def body_lines(body):
    return {l.strip() for l in body.splitlines() if l.strip() and not l.startswith("#")}


def test_the_three_roles_and_their_role_files():
    assert [p.name for p in TYPE_ROLES] == ["content-lead.md", "post-checker.md", "writer.md"]
    t = yaml.safe_load((TYPE / "type.yaml").read_text())
    assert {a["role_file"] for a in t["agents"].values()} == {f"roles/{p.name}" for p in TYPE_ROLES}


@pytest.mark.parametrize("path", TYPE_ROLES, ids=lambda p: p.name)
def test_role_is_valid_and_extends_by_adding_only_its_own_lines(path):
    fields, body = split(path)
    schema_validator(BASE + "records/role.json").validate(fields)
    t = yaml.safe_load((TYPE / "type.yaml").read_text())
    agent = t["agents"][fields["name"]]
    assert agent["role_file"] == f"roles/{path.name}"
    assert fields["kind"] == agent["kind"] == fields["extends"]
    generic, generic_body = split(ROLES / f"{fields['extends']}.md")
    for key in LISTS:
        assert not set(fields[key]) & set(generic[key]), f"{key} repeats the generic role"
    assert not body_lines(body) & body_lines(generic_body)
    assert f"Read the generic {fields['extends']} role first; this file only adds to it." in body  # cites it
    steps = set(re.findall(r"^### (.+)$", generic_body, re.M))
    added = re.findall(r"^### (.+), also:$", body, re.M)
    assert added and all(a in steps for a in added), set(added) - steps


@pytest.mark.parametrize("path", TYPE_ROLES, ids=lambda p: p.name)
def test_cited_commands_exist(path):
    cli = (CORE / "docs" / "cli.md").read_text()
    for span in re.findall(r"`([^`]+)`", path.read_text()):
        words = span.removeprefix("ns.py ").split()
        if words and words[0] in {"calendar", "plan", "effect", "tasks", "record", "ledger", "hash"}:
            cmd = " ".join(words[:2]) if len(words) > 1 and not words[1].startswith("-") else words[0]
            assert f"`{cmd}" in cli or f"`ns.py {cmd}" in cli or f"{cmd} " in cli, f"{path.name}: {cmd}"


@pytest.mark.parametrize("path", TYPE_ROLES, ids=lambda p: p.name)
def test_cited_principles_exist(path):
    known = {f"P{n}" for n in range(1, 13)} | set(v.principle_ids((TYPE / "principles.md").read_text()))
    cited = set(re.findall(r"\b[PCD]\d+\b", path.read_text()))
    assert cited <= known, cited - known


def test_the_roles_carry_their_principles():
    text = {p.stem: p.read_text() for p in TYPE_ROLES}
    assert {"C1", "C2", "C5"} <= set(re.findall(r"\bC\d\b", text["content-lead"]))
    assert {"C2", "C3", "C4", "C5"} <= set(re.findall(r"\bC\d\b", text["writer"]))
    assert {"C1", "C3", "C4"} <= set(re.findall(r"\bC\d\b", text["post-checker"]))
    assert "effect done-by-owner" in text["content-lead"] and "orchestrator" in text["content-lead"]  # its writer
    assert "calendar add" in text["content-lead"] and "calendar" not in fields_tools("writer")
    assert "signed out" in text["post-checker"] and "`web`" in text["post-checker"]


def fields_tools(agent):
    return yaml.safe_load((TYPE / "type.yaml").read_text())["agents"][agent]["tools"]


def test_principles_list_c1_to_c5():
    assert v.principle_ids((TYPE / "principles.md").read_text()) == ["C1", "C2", "C3", "C4", "C5"]


def test_no_relative_links():
    """Role files are read from a pinned copy (factories/<name>/type/), where links into the skill don't resolve."""
    for path in TYPE_ROLES:
        assert not re.findall(r"\]\((?!https://)[^)]+\)", path.read_text()), path.name
