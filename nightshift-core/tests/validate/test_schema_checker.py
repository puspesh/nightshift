"""T6: the stdlib schema checker agrees with jsonschema on T3's fixtures, and the
stdlib YAML subset parser agrees with PyYAML on every config file in the repo.

jsonschema and pyyaml are test-only; the skill's code stays stdlib.
"""
from __future__ import annotations

import pathlib

import pytest

from nslib.effective import YamlError, parse_yaml, split_front_matter
from nslib.validate import schema_errors

yaml = pytest.importorskip("yaml")

CORE = pathlib.Path(__file__).resolve().parents[2]
FIX = CORE / "tests" / "config" / "fixtures"
GOOD = {
    "spec-website-factory.yaml": "factory", "spec-nightshift.yaml": "nightshift",
    "core-nightshift.yaml": "nightshift", "table-development.yaml": "factory",
    "table-content.yaml": "factory", "table-website.yaml": "factory",
    "example-type.yaml": "factory-type", "example-type-registry.yaml": "type-registry",
    "example-type-lock.yaml": "type-lock",
}
ADAPTER = {"code_host": "code-host", "task_store": "task-store", "host": "host", "uptime": "uptime",
           "other_model": "other-model"}
BASE = "https://schemas.nightshift.invalid/schemas/"


def _schema_for(name: str) -> str:
    if name in ADAPTER:
        return BASE + f"adapters/{ADAPTER[name]}.schema.json"
    return {"registry-override": "type-registry"}.get(name, name)


YAML_FILES = sorted(FIX.rglob("*.yaml")) + sorted((CORE / "registry" / "effects").glob("*.yaml"))


@pytest.mark.parametrize("path", YAML_FILES, ids=lambda p: p.name)
def test_parser_matches_pyyaml(path):
    text = path.read_text()
    assert parse_yaml(text) == yaml.safe_load(text)


@pytest.mark.parametrize("fname,schema", sorted(GOOD.items()))
def test_good_fixtures_pass(fname, schema):
    assert schema_errors(parse_yaml((FIX / "good" / fname).read_text()), schema) == []


@pytest.mark.parametrize("path", sorted((FIX / "bad").glob("*.yaml")), ids=lambda p: p.name)
def test_bad_fixtures_fail(path):
    text = path.read_text()
    schema = text.splitlines()[0].split("schema:")[1].split(";")[0].strip()
    assert schema_errors(parse_yaml(text), _schema_for(schema))


@pytest.mark.parametrize("path", sorted((CORE / "registry" / "effects").glob("*.yaml")), ids=lambda p: p.name)
def test_core_registry_passes(path):
    assert schema_errors(parse_yaml(path.read_text()), "effect") == []


def test_record_examples_pass():
    """The checker also handles allOf, if and then, used by record schemas."""
    import json
    for p in sorted((CORE / "schemas" / "records").glob("*.json")):
        s = json.loads(p.read_text())
        for ex in s.get("examples", []):
            assert schema_errors(ex, s["$id"]) == [], p.name


def test_record_if_then():
    sid = "https://schemas.nightshift.invalid/records/change.json"
    import json
    ex = json.loads((CORE / "schemas/records/change.json").read_text())["examples"][0]
    ex = dict(ex)
    del ex["validator"]  # approved without validator output
    assert schema_errors(ex, sid)


@pytest.mark.parametrize("text,expected", [
    ("a: 1\nb: -2\nc: 1.5\nd: true\ne: null\nf: ~\n", {"a": 1, "b": -2, "c": 1.5, "d": True, "e": None, "f": None}),
    ("a: \"x: y #z\"  # comment\n", {"a": "x: y #z"}),
    ("a: 'it''s'\n", {"a": "it's"}),
    ("a: [1, \"b, c\", [d]]\n", {"a": [1, "b, c", ["d"]]}),
    ("a: {k: v, n: [1, 2]}\n", {"a": {"k": "v", "n": [1, 2]}}),
    ("a:\n- x\n- k: v\n  m: n\n", {"a": ["x", {"k": "v", "m": "n"}]}),
    ("a:\n  b:\n    c: d\n", {"a": {"b": {"c": "d"}}}),
    ("url: https://example.invalid/a#b\n", {"url": "https://example.invalid/a#b"}),
    ("service:code_host: x\n", {"service:code_host": "x"}),
    ("", None),
])
def test_parser_cases(text, expected):
    assert parse_yaml(text) == expected
    assert yaml.safe_load(text) == expected


@pytest.mark.parametrize("text", [
    "a: |\n  multi\n", "a: &x 1\n", "a: !tag 1\n", "a: 1\na: 2\n", "a: [1, 2\n", "a:\n   b: 1\n  c: 2\n",
    "a: \"open\n",
])
def test_parser_refuses_outside_the_subset(text):
    with pytest.raises(YamlError):
        parse_yaml(text)


def test_front_matter():
    fields, body = split_front_matter("---\nid: x\nn: 2\n---\n# Body\n")
    assert fields == {"id": "x", "n": 2} and body == "# Body\n"
    assert split_front_matter("no front matter\n") == ({}, "no front matter\n")
    with pytest.raises(YamlError):
        split_front_matter("---\nid: x\n")


def test_length_and_field_counts():
    base = "https://schemas.nightshift.invalid/records/common.json"
    from nslib import validate as v
    out = []
    v._check("abcdef", {"maxLength": 3}, base, "", out)
    v._check({}, {"minProperties": 1}, base, "", out)
    v._check({"a": 1, "b": 2}, {"maxProperties": 1}, base, "", out)
    assert len(out) == 3
