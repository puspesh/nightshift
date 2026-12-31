"""T3: config, registry and adapter schemas validate the spec's own examples.

Needs pyyaml and jsonschema (test-only; the skill's own code stays stdlib).
Run: python -m pytest nightshift-core/tests/config
"""
import json
import pathlib

import pytest

yaml = pytest.importorskip("yaml")
jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = pathlib.Path(__file__).resolve().parents[2]  # nightshift-core/
FIX = pathlib.Path(__file__).parent / "fixtures"
SCHEMA_FILES = sorted((ROOT / "schemas").rglob("*.schema.json")) + [ROOT / "registry" / "effect.schema.json"]

MERGE_RULES = {"replace", "down", "order", "shrink", "grow", "merge"}
KEY_RULES = {"shrink", "fixed", "order"}


def load_schemas():
    out = {}
    for p in SCHEMA_FILES:
        s = json.loads(p.read_text())
        out[s["$id"]] = s
    return out


SCHEMAS = load_schemas()
REGISTRY = referencing.Registry().with_resources(
    (i, referencing.Resource.from_contents(s)) for i, s in SCHEMAS.items()
)
BASE = "https://schemas.nightshift.invalid/"
BY_NAME = {
    "nightshift": BASE + "schemas/config/nightshift.schema.json",
    "factory": BASE + "schemas/config/factory.schema.json",
    "factory-type": BASE + "schemas/config/factory-type.schema.json",
    "type-lock": BASE + "schemas/config/type-lock.schema.json",
    "effect": BASE + "registry/effect.schema.json",
    "registry-override": BASE + "registry/effect.schema.json#/$defs/type_registry",
    "host": BASE + "schemas/adapters/host.schema.json",
    "code_host": BASE + "schemas/adapters/code-host.schema.json",
    "uptime": BASE + "schemas/adapters/uptime.schema.json",
    "task_store": BASE + "schemas/adapters/task-store.schema.json",
    "other_model": BASE + "schemas/adapters/other-model.schema.json",
    "calendar": BASE + "schemas/adapters/calendar.schema.json",
}


def validator(name):
    ref = BY_NAME[name]
    schema = {"$ref": ref}
    return jsonschema.Draft202012Validator(schema, registry=REGISTRY,
                                           format_checker=jsonschema.FormatChecker())


GOOD = {
    "spec-website-factory.yaml": "factory",
    "spec-nightshift.yaml": "nightshift",
    "core-nightshift.yaml": "nightshift",
    "table-development.yaml": "factory",
    "table-content.yaml": "factory",
    "table-website.yaml": "factory",
    "example-type.yaml": "factory-type",
    "example-type-registry.yaml": "registry-override",
    "example-type-lock.yaml": "type-lock",
    "spec-host-vercel.yaml": "host",
    "example-code-host.yaml": "code_host",
    "example-task-store.yaml": "task_store",
    "example-calendar.yaml": "calendar",
}


def test_every_schema_is_valid_json_schema():
    for s in SCHEMAS.values():
        jsonschema.Draft202012Validator.check_schema(s)


def test_every_good_fixture_is_listed():
    assert {p.name for p in (FIX / "good").glob("*.yaml")} == set(GOOD)


@pytest.mark.parametrize("fname,schema", sorted(GOOD.items()))
def test_good_fixture_validates(fname, schema):
    data = yaml.safe_load((FIX / "good" / fname).read_text())
    errors = [e.message for e in validator(schema).iter_errors(data)]
    assert errors == []


BAD = sorted(p.name for p in (FIX / "bad").glob("*.yaml"))


@pytest.mark.parametrize("fname", BAD)
def test_bad_fixture_fails(fname):
    text = (FIX / "bad" / fname).read_text()
    schema = text.splitlines()[0].split("schema:")[1].split(";")[0].strip()
    data = yaml.safe_load(text)
    assert list(validator(schema).iter_errors(data)), fname


@pytest.mark.parametrize("path", sorted((ROOT / "registry" / "effects").glob("*.yaml")), ids=lambda p: p.name)
def test_core_registry_entry(path):
    data = yaml.safe_load(path.read_text())
    assert [e.message for e in validator("effect").iter_errors(data)] == []
    assert data["name"] == path.stem
    # an effect that may ever be auto needs a check and an undo (spec, validator rules)
    if not data["never_auto"]:
        assert data["undo"] is not None and data["verified_when"] and data.get("verifiable", True)


def test_core_registry_has_the_core_entries():
    names = {p.stem for p in (ROOT / "registry" / "effects").glob("*.yaml")}
    assert {"merge_code_pr", "env_var_change"} <= names


def _walk_merge(node, where):
    """Every field of a factory definition says how it merges (docs/config.md)."""
    if "$ref" in node and "x-merge" not in node:
        return  # resolved where the ref points
    rule = node.get("x-merge")
    assert rule in MERGE_RULES, f"{where}: x-merge missing or unknown"
    if rule == "order":
        assert isinstance(node.get("x-order"), list) and len(node["x-order"]) >= 2, where
    if rule == "merge":
        if "properties" in node:
            for k, v in node["properties"].items():
                _walk_merge(v, f"{where}.{k}")
        if isinstance(node.get("additionalProperties"), dict):
            assert node.get("x-keys") in KEY_RULES, f"{where}: map needs x-keys"
            _walk_merge(node["additionalProperties"], f"{where}.*")


def test_every_definition_field_has_a_merge_rule():
    defs = SCHEMAS[BASE + "schemas/config/definition.schema.json"]["$defs"]
    for name, node in defs.items():
        _walk_merge(node, name)
    for name in ("stage_wait_limits",):
        _walk_merge(SCHEMAS[BASE + "schemas/config/nightshift.schema.json"]["$defs"][name], name)


def test_factory_and_type_share_definition_fields():
    t = SCHEMAS[BASE + "schemas/config/factory-type.schema.json"]["properties"]
    f = SCHEMAS[BASE + "schemas/config/factory.schema.json"]["properties"]
    type_only = {"type", "version", "description", "skill_major", "services", "plan_home", "task_kinds",
                 "principle_pack", "registry", "setup"}
    assert set(t) - type_only == set(f) - {"factory"}


SUBSET_FILES = sorted(FIX.rglob("*.yaml")) + sorted((ROOT / "registry" / "effects").glob("*.yaml"))


@pytest.mark.parametrize("path", SUBSET_FILES, ids=lambda p: p.name)
def test_yaml_stays_in_the_subset(path):
    """docs/config.md, YAML subset: no flow maps, anchors, tags or multi-line strings."""
    import re
    for n, line in enumerate(path.read_text().splitlines(), 1):
        code = line.split(" #")[0] if not line.lstrip().startswith("#") else ""
        assert not re.search(r":\s*\{|^\s*-\s*\{", code), f"{path.name}:{n} flow map"
        assert not re.search(r":\s*[|>][-+]?\s*$", code), f"{path.name}:{n} multi-line string"
        assert not re.search(r"(^|\s)[&*!][A-Za-z]", code), f"{path.name}:{n} anchor or tag"
