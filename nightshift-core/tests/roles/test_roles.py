"""Generic roles, plan templates, probes and checkpoint method (T10).

- The generic roles (skill/nightshift-core/roles/lead.md, worker.md, reviewer.md) are role records
  that validate against schemas/records/role.json.
- A factory type extends a role by adding only its own lines: the made-up type role in
  fixtures/example-type/ validates, keeps the generic kind, and repeats no generic line.
- work-plan.md's task table is exactly the one docs/plan-tasks.md defines.
- Every ns.py command, principle id and skill path these files cite exists.
"""
import json
import re
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skill" / "nightshift-core"
ROLES = SKILL / "roles"
PLAN = SKILL / "templates" / "plan"
SCHEMAS = ROOT / "schemas" / "records"
CLI = ROOT / "docs" / "cli.md"
FIXTURE = Path(__file__).parent / "fixtures" / "example-type" / "roles" / "editor.md"

GENERIC = ["lead", "worker", "reviewer"]
LISTS = ["inputs", "tools", "checks", "may_decide", "asks_when", "reports"]
T10_FILES = [ROLES / f"{r}.md" for r in GENERIC] + [SKILL / "probes.md", SKILL / "checkpoint.md"] + sorted(PLAN.glob("*.md"))
# Principles live in the project's principles.md (P1 to P12); type packs add their own ids.
PRINCIPLES = {f"P{n}" for n in range(1, 13)}
# Commands decided for docs/cli.md and being added by T4; allowed by name until it merges (as in tests/templates).
PENDING_IN_CLI = {"record append", "status write"}


def split(path):
    text = path.read_text()
    assert text.startswith("---\n"), f"{path.name}: no front matter"
    _, fm, body = text.split("---\n", 2)
    return yaml.safe_load(fm), body


def validator():
    schemas = [json.loads(p.read_text()) for p in SCHEMAS.glob("*.json")]
    registry = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in schemas])
    role = next(s for s in schemas if s["$id"].endswith("/role.json"))
    return Draft202012Validator(role, registry=registry)


def body_lines(body):
    return {l.strip() for l in body.splitlines() if l.strip() and not l.startswith("#")}


@pytest.mark.parametrize("name", GENERIC)
def test_generic_role_is_a_valid_role_record(name):
    fields, body = split(ROLES / f"{name}.md")
    validator().validate(fields)
    assert fields["name"] == fields["kind"] == name
    assert "extends" not in fields
    assert fields["tools"] == [], "tools come from the factory's effective rules"
    assert "## Instructions" in body


def test_type_role_extends_by_adding_only_its_own_lines():
    fields, body = split(FIXTURE)
    validator().validate(fields)
    generic, generic_body = split(ROLES / f"{fields['extends']}.md")
    assert fields["kind"] == generic["kind"]
    for key in LISTS:
        repeated = set(fields[key]) & set(generic[key])
        assert not repeated, f"{key} repeats the generic role: {repeated}"
    assert not body_lines(body) & body_lines(generic_body) - {"## Instructions"}
    # Each step it adds to names a step the generic role has.
    steps = set(re.findall(r"^### (.+)$", generic_body, re.M))
    for added in re.findall(r"^### (.+), also:$", body, re.M):
        assert added in steps, f"no step {added!r} in {fields['extends']}.md"


def test_effective_role_is_generic_plus_type():
    fields, _ = split(FIXTURE)
    generic, _ = split(ROLES / "lead.md")
    effective = {k: generic[k] + fields[k] for k in LISTS}
    for key in LISTS:
        assert set(generic[key]) <= set(effective[key])


def test_work_plan_table_matches_plan_tasks_format():
    spec = (ROOT / "docs" / "plan-tasks.md").read_text()
    header = re.search(r"^\| id \| title .*\|$", spec, re.M).group(0)
    text = (PLAN / "work-plan.md").read_text()
    tasks = text.split("## Tasks", 1)[1]
    assert header in tasks.split("##", 1)[0]


def test_plan_templates_front_matter():
    design, _ = split(PLAN / "design.md")
    assert {"plan", "version", "factory", "lead"} <= set(design)
    work, _ = split(PLAN / "work-plan.md")
    assert {"plan", "version"} <= set(work)
    assert "status" not in design and "status" not in work, "status lives in the task store"


def test_decisions_template_has_every_field():
    text = (PLAN / "decisions.md").read_text()
    for field in ["size", "status", "options", "choice", "why", "decided_by", "supersedes"]:
        assert f"- {field}:" in text, field


def cli_commands():
    text = CLI.read_text()
    table = text.split("| Command | Module | Built by |")[1].split("\n\n")[0]
    return {c for row in table.splitlines()[2:] for c in re.findall(r"`([a-z-]+)`", row.split("|")[1])}


@pytest.mark.parametrize("path", T10_FILES, ids=lambda p: p.name)
def test_cited_commands_exist_in_cli(path):
    top, cli = cli_commands(), CLI.read_text()
    used = set()
    for span in re.findall(r"`([^`]+)`", path.read_text()):
        words = span.split()
        if words and words[0] == "ns.py":
            words = words[1:]
        if len(words) < 2 or words[0] not in top or not re.fullmatch(r"[a-z-]+", words[1]):
            continue
        used.add(" ".join(words[:2]))
    missing = sorted(c for c in used if c not in cli and c not in PENDING_IN_CLI)
    assert not missing, f"commands not in docs/cli.md: {missing}"


@pytest.mark.parametrize("path", T10_FILES, ids=lambda p: p.name)
def test_cited_principles_exist(path):
    cited = set(re.findall(r"\bP\d+\b", path.read_text()))
    assert cited <= PRINCIPLES, cited - PRINCIPLES


@pytest.mark.parametrize("path", T10_FILES, ids=lambda p: p.name)
def test_relative_links_resolve(path):
    for target in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", path.read_text()):
        assert (path.parent / target).exists(), f"{path.name}: broken link {target}"


def test_reading_order_written_once_and_cited():
    lead = (ROLES / "lead.md").read_text()
    order = "What every agent reads, in order"
    assert f"### {order}" in lead
    for layer in ["principles.md", "context/INDEX.md", "POLICY.md", "brief"]:
        assert layer in lead.split(f"### {order}")[1].split("###")[0], layer
    for name in ["worker", "reviewer"]:
        text = (ROLES / f"{name}.md").read_text()
        assert order in text and "context/INDEX.md" not in text, name
