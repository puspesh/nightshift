"""content-type T1 (S12, acceptance check 1): the content factory type (types/content/).

- type.yaml matches the factory-type schema, and the config validator passes a project that pins it
  with the calendar's files adapter and a made-up drive connector.
- Its registry matches registry/effect.schema.json and only tightens: its two effect types are its
  own, done by the owner, and send_email can never be made auto.
- `/factory new content` proposes a change for such a project.
- principles.md holds C1 to C5.
All values are made up.
"""
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

from nslib import validate as v
from nslib.hashing import digest_tree

yaml = pytest.importorskip("yaml")
jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

CORE = Path(__file__).resolve().parents[3]
TYPE = CORE / "types" / "content"
BASE = "https://schemas.nightshift.invalid/"
PROJECT_PRINCIPLES = "\n".join(f"| P{n} | rule {n} | why | who |" for n in range(1, 13))
NIGHTSHIFT = """skill: nightshift-core 0.1
time_zone: UTC
repos: []
services:
  task_store: files
  calendar: files
threads_max: 6
incident_slots: 1
steward: "07:00"
models:
  default: opus
  reviewer: fable
factories: [{factories}]
"""
FACTORY = """factory: social
tools:
  drive:
    connector: example_drive
"""


def schema_validator(ref):
    schemas = [json.loads(p.read_text()) for p in sorted((CORE / "schemas").rglob("*.json"))]
    schemas.append(json.loads((CORE / "registry" / "effect.schema.json").read_text()))
    reg = referencing.Registry().with_resources(
        (s["$id"], referencing.Resource.from_contents(s)) for s in schemas if "$id" in s)
    return jsonschema.Draft202012Validator({"$ref": ref}, registry=reg)


def load(name):
    return yaml.safe_load((TYPE / name).read_text())


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


# --- type.yaml and registry.yaml ---------------------------------------------------


def test_type_matches_schema():
    schema_validator(BASE + "schemas/config/factory-type.schema.json").validate(load("type.yaml"))


def test_type_has_the_designs_settled_points():
    t = load("type.yaml")
    assert t["services"]["required"] == ["task_store", "calendar"]
    assert t["tools"]["calendar"] == {"role": "calendar"}  # the service role, not a connector (D1)
    assert t["tools"]["tasks"] == {"role": "task_store"}
    assert {k: t["tools"][k] for k in ("drive", "design", "web")} == {
        "drive": {"connector": "docs_store"}, "design": {"connector": "design_tool"}, "web": {"connector": "web_fetch"}}
    assert t["plan_home"] == {"where": "project_files", "path": "factories/{factory}/plans/{slug}/", "approved_by": "card"}
    assert [(a["name"], a["lead"]) for a in t["areas"]] == [("posts", "content-lead")]
    assert t["actions"] == {"publish_post": "approval", "send_email": "approval"}
    assert (t["mode"], t["lifetime"]) == ("hands-on", "always-on")
    assert [g["id"] for g in t["goals"]] == ["G1"]
    assert [i["kind"] for i in t["intake"]] == ["post-request"]
    assert "design-sign-in" in [s["id"] for s in t["setup"]["tool:design"]]
    weekly = [tr for tr in t["triggers"] if tr["kind"] == "schedule"]
    assert [tr["does"] for tr in weekly] == ["Plan the week from the calendar."]
    assert "repo" not in json.dumps(t["scope"]) and "code_host" not in json.dumps(t)  # no repo, no code host


def test_registry_matches_schema_and_only_tightens():
    reg = load("registry.yaml")
    schema_validator(BASE + "registry/effect.schema.json#/$defs/type_registry").validate(reg)
    core = {p.stem for p in (CORE / "registry" / "effects").glob("*.yaml")}
    assert set(reg) == {"publish_post", "send_email"} and not set(reg) & core  # its own types; no core entry replaced
    for name, entry in reg.items():
        assert entry["executor"]["who"] == ["owner"] and entry["through"] is None, name  # C2: the owner does it
        assert entry["key"][-1] == "package_hash" and entry["checker"] == "reviewer", name  # C1; the post-checker
    assert reg["send_email"]["never_auto"] is True and reg["send_email"]["undo"] is None


def test_principles_hold_c1_to_c5():
    text = (TYPE / "principles.md").read_text()
    rows = re.findall(r"^\| (C\d) \| \*\*(.+?)\*\*", text, re.M)
    assert [r[0] for r in rows] == ["C1", "C2", "C3", "C4", "C5"]
    assert dict(rows) == {
        "C1": "Only the approved package goes out.", "C2": "The owner publishes and sends.",
        "C3": "Every claim has a source.", "C4": "Voice and audience come from the context docs.",
        "C5": "Every planned item is on the calendar."}
    design = (CORE.parent / "docs" / "plans" / "content-type" / "design.md")
    if design.is_file():  # the design's rule text, word for word
        for cid, rule in re.findall(r"^\| (C\d) \| (.+) \|$", design.read_text(), re.M):
            assert f"| {cid} | {rule} |" in text, cid


# --- a project that pins the type --------------------------------------------------


def pin(root: Path, factory: str, factory_yaml: str):
    fdir = root / "factories" / factory
    shutil.copytree(TYPE, fdir / "type")
    write(fdir / "factory.yaml", factory_yaml)
    write(fdir / "type.lock.yaml", "\n".join([
        "type: content", 'version: "0.1.0"', "source:", "  repo: example-owner/nightshift", '  commit: "0123abc"',
        f'hash: "{digest_tree(fdir / "type")}"', 'locked_at: "2026-12-31T10:00:00Z"',
        "change: orchestrator-20261231T100000Z-ab12"]) + "\n")


@pytest.fixture
def social(ns_root):
    write(ns_root / "nightshift.yaml", NIGHTSHIFT.format(factories="social"))
    write(ns_root / "principles.md", PROJECT_PRINCIPLES + "\n")
    pin(ns_root, "social", FACTORY)
    return ns_root


def test_a_project_pinning_the_type_validates(social):
    assert v.validate(social)["findings"] == []


def test_the_factory_gets_the_types_own_effects_and_no_merge(social):
    from nslib import effective as eff
    parts = eff.factory_parts(social, "social")
    d = eff.merge_definition(parts["type"], parts["factory"])
    assert d["tools"]["drive"] == {"connector": "example_drive"}  # the made-up connector is a setting
    effects = eff.merge_registry(eff.core_registry(), parts["type_registry"], eff.service_roles(parts["type"], d))
    assert {"publish_post", "send_email"} <= set(effects) and "merge_code_pr" not in effects


def test_send_email_can_never_be_auto(social):
    fy = social / "factories" / "social" / "factory.yaml"
    fy.write_text(fy.read_text() + "actions:\n  publish_post: approval\n  send_email: auto\n")
    assert "auto-effects" in {f["rule"] for f in v.validate(social)["findings"]}


# --- /factory new content -----------------------------------------------------------


def test_factory_new_content_proposes_a_change(tmp_path):
    sys.path.insert(0, str(CORE / "tests" / "apply"))
    from apply_helpers import SOURCE, block, ok, validate, write as write_rec
    from test_change_path import init_project

    files = tmp_path / "project-files"
    files.mkdir()
    (files / "principles.md").write_text("# Principles\n\n| Id | Rule |\n|---|---|\n| P1 | Keep it simple. |\n")
    root = init_project(files)
    (root / "nightshift.yaml").write_text(
        (root / "nightshift.yaml").read_text().replace("task_store: null", "task_store: files")
        .replace("services:\n", "services:\n  calendar: files\n", 1))
    tdir = tmp_path / "master" / "types" / "content"
    shutil.copytree(TYPE, tdir)
    req = write_rec(tmp_path / "new-social.md", {"command": "/factory new content", "short": "New social",
                                                  "type_from": str(tdir), "type_source": SOURCE},
                    block("factories/social/factory.yaml", FACTORY))
    out = ok(root, "orchestrator", "change", "propose", "--factory", "social", "--from", req)
    assert out["class"] == "loosen" and out["id"]
    code, res = validate(root, out["id"])
    assert code == 0, res
    from nslib.effective import read_change
    fields, _, files_in, _ = read_change(root, out["id"])
    assert fields["command"] == "/factory new content" and "factories/social/factory.yaml" in files_in
