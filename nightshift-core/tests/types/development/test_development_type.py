"""T14: the development factory type (types/development/).

- type.yaml and registry.yaml match their schemas, and the T6 validator passes
  a project that pins the type as it is, and one where the factory builds
  nightshift itself (public repo, a base branch other than the default).
- The type's registry only tightens: env_var_change can't be made auto.
- Each role file extends a generic role by adding only its own lines, and
  cites only commands, principles and steps that exist.
- The type carries no repo, owner or branch of its own: those are settings.
"""
import json
import re
import shutil
from pathlib import Path

import pytest

from nslib import validate as v
from nslib.hashing import digest_tree

yaml = pytest.importorskip("yaml")
jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

CORE = Path(__file__).resolve().parents[3]
TYPE = CORE / "types" / "development"
ROLES = CORE / "skill" / "nightshift-core" / "roles"
FIX = Path(__file__).parent / "fixtures" / "self-hosting"
LISTS = ["inputs", "tools", "checks", "may_decide", "asks_when", "reports"]
TYPE_ROLES = sorted((TYPE / "roles").glob("*.md"))
PROJECT_PRINCIPLES = "\n".join(f"| P{n} | rule {n} | why | who |" for n in range(1, 13))


def schema_validator(ref):
    schemas = [json.loads(p.read_text()) for p in sorted((CORE / "schemas").rglob("*.json"))]
    schemas.append(json.loads((CORE / "registry" / "effect.schema.json").read_text()))
    reg = referencing.Registry().with_resources(
        (s["$id"], referencing.Resource.from_contents(s)) for s in schemas if "$id" in s)
    return jsonschema.Draft202012Validator({"$ref": ref}, registry=reg)


BASE = "https://schemas.nightshift.invalid/"


def test_type_matches_schema():
    schema_validator(BASE + "schemas/config/factory-type.schema.json").validate(
        yaml.safe_load((TYPE / "type.yaml").read_text()))


def test_registry_matches_schema_and_only_tightens():
    reg = yaml.safe_load((TYPE / "registry.yaml").read_text())
    schema_validator(BASE + "registry/effect.schema.json#/$defs/type_registry").validate(reg)
    core = {p.stem for p in (CORE / "registry" / "effects").glob("*.yaml")}
    assert set(reg) <= core, "the development type adds no effect types of its own"


# --- a project that pins the type ------------------------------------------------


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def pin(root: Path, factory: str, factory_yaml: str):
    fdir = root / "factories" / factory
    shutil.copytree(TYPE, fdir / "type")
    write(fdir / "factory.yaml", factory_yaml)
    write(fdir / "type.lock.yaml", "\n".join([
        "type: development",
        'version: "0.1.0"',
        "source:",
        "  repo: example-owner/nightshift",
        '  commit: "0123abc"',
        f'hash: "{digest_tree(fdir / "type")}"',
        'locked_at: "2026-12-30T10:00:00Z"',
        "change: orchestrator-20261230T100000Z-ab12",
    ]) + "\n")


@pytest.fixture
def self_hosting(ns_root):
    write(ns_root / "nightshift.yaml", (FIX / "nightshift.yaml").read_text())
    write(ns_root / "principles.md", PROJECT_PRINCIPLES + "\n")
    pin(ns_root, "nightshift-dev", (FIX / "factory.yaml").read_text())
    return ns_root


def test_self_hosting_factory_validates(self_hosting):
    out = v.validate(self_hosting)
    assert out["findings"] == []


def test_self_hosting_factory_matches_factory_schema():
    schema_validator(BASE + "schemas/config/factory.schema.json").validate(
        yaml.safe_load((FIX / "factory.yaml").read_text()))
    schema_validator(BASE + "schemas/config/nightshift.schema.json").validate(
        yaml.safe_load((FIX / "nightshift.yaml").read_text()))


def test_bare_type_validates(ns_root):
    """A factory.yaml with only its name: the type alone is a complete definition, except that
    its plans are approved by merge, so a real factory must put a repo in its area's scope."""
    write(ns_root / "nightshift.yaml", (FIX / "nightshift.yaml").read_text()
          .replace("factories: [nightshift-dev]", "factories: [dev]"))
    write(ns_root / "principles.md", PROJECT_PRINCIPLES + "\n")
    pin(ns_root, "dev", "factory: dev\n")
    assert [f["message"] for f in v.validate(ns_root)["findings"]] == [
        "plan_home approved_by merge needs a repo in area 'code''s scope"]


def test_effective_base_branch_is_a_tool_option(self_hosting):
    from nslib import effective as eff
    parts = eff.factory_parts(self_hosting, "nightshift-dev")
    d = eff.merge_definition(parts["type"], parts["factory"])
    assert d["tools"]["code"]["options"]["base_branch"] == {"nightshift": "nightshift-core"}
    assert "options" not in parts["type"]["tools"]["code"], "the type names no branch"


def test_env_var_change_can_never_be_auto(self_hosting):
    fy = self_hosting / "factories" / "nightshift-dev" / "factory.yaml"
    fy.write_text(fy.read_text() + "actions:\n  merge_code_pr: approval\n  env_var_change: auto\n")
    rules = {f["rule"] for f in v.validate(self_hosting)["findings"]}
    assert "auto-effects" in rules


def test_registry_checks_reach_the_effective_entry(self_hosting):
    from nslib import effective as eff
    parts = eff.factory_parts(self_hosting, "nightshift-dev")
    effects = eff.merge_registry(eff.core_registry(), parts["type_registry"])
    ids = [c["id"] for c in effects["merge_code_pr"]["pre_check"]]
    assert "reviewed-head" in ids and "base-is-factory-base" in ids


# --- roles -------------------------------------------------------------------------


def split(path):
    _, fm, body = path.read_text().split("---\n", 2)
    return yaml.safe_load(fm), body


def body_lines(body):
    return {l.strip() for l in body.splitlines() if l.strip() and not l.startswith("#")}


def test_every_agent_has_its_role_file():
    t = yaml.safe_load((TYPE / "type.yaml").read_text())
    files = {a["role_file"] for a in t["agents"].values()}
    assert files == {f"roles/{p.name}" for p in TYPE_ROLES}


@pytest.mark.parametrize("path", TYPE_ROLES, ids=lambda p: p.name)
def test_role_extends_by_adding_only_its_own_lines(path):
    fields, body = split(path)
    schema_validator(BASE + "records/role.json").validate(fields)
    t = yaml.safe_load((TYPE / "type.yaml").read_text())
    agent = t["agents"][fields["name"]]
    assert fields["kind"] == agent["kind"] == fields["extends"]
    generic, generic_body = split(ROLES / f"{fields['extends']}.md")
    for key in LISTS:
        assert not set(fields[key]) & set(generic[key]), f"{key} repeats the generic role"
    assert not body_lines(body) & body_lines(generic_body)
    steps = set(re.findall(r"^### (.+)$", generic_body, re.M))
    for added in re.findall(r"^### (.+), also:$", body, re.M):
        assert added in steps, f"no step {added!r} in {fields['extends']}.md"


def cli_text():
    return (CORE / "docs" / "cli.md").read_text()


TEXT_FILES = TYPE_ROLES + [TYPE / "principles.md", TYPE / "templates" / "claude-checkpoint.md"]


@pytest.mark.parametrize("path", TEXT_FILES, ids=lambda p: p.name)
def test_cited_commands_exist(path):
    cli = cli_text()
    for span in re.findall(r"`([^`]+)`", path.read_text()):
        words = span.removeprefix("ns.py ").split()
        if len(words) >= 2 and words[0] in {"code", "tasks", "effect", "config", "record", "ledger", "secrets", "id"}:
            cmd = " ".join(words[:2]) if not words[1].startswith("<") else words[0]
            assert f"`{cmd}" in cli or f"`ns.py {cmd}" in cli or f"{cmd} " in cli, f"{path.name}: {cmd}"


@pytest.mark.parametrize("path", TEXT_FILES, ids=lambda p: p.name)
def test_cited_principles_exist(path):
    pack = set(v.principle_ids((TYPE / "principles.md").read_text()))
    known = {f"P{n}" for n in range(1, 13)} | pack
    cited = set(re.findall(r"\b[PD]\d+\b", path.read_text()))
    assert cited <= known, cited - known


def test_principle_pack_ids():
    ids = v.principle_ids((TYPE / "principles.md").read_text())
    assert ids == [f"D{n}" for n in range(1, len(ids) + 1)]


def test_checkpoint_template_has_both_markers():
    text = (TYPE / "templates" / "claude-checkpoint.md").read_text()
    assert text.count("nightshift:checkpoint start") == 1
    assert text.count("nightshift:checkpoint end") == 1


def test_no_relative_links():
    """Role files are read from a pinned copy (factories/<name>/type/), where links into the skill don't resolve."""
    for path in TEXT_FILES:
        assert not re.findall(r"\]\((?!https://)[^)]+\)", path.read_text()), path.name


def test_type_names_no_repo_owner_or_branch():
    """Which repo, its address and its base branch are settings of a project and a factory."""
    text = "\n".join(p.read_text() for p in TYPE.rglob("*") if p.is_file())
    for word in ["nightshift-core", "main", "master"]:
        assert not re.search(rf"\b{word}\b", text), word
    assert not re.search(r"^\s*(address|base_branch):", text, re.M), "an address or base branch is a setting"
