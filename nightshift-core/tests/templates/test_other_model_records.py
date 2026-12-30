"""S9 T1: the ask-model contract (other-model v1, acceptance check 1, the docs and run record part).

The run record's `other_model_calls` entries carry `at`, `tool`, `adapter`, `sent`, `result` and
`effect`, with a filled example that validates; docs/cli.md lists `ask-model` with its steps in order
and its exit codes (exit 9 until T2); docs/adapters.md describes the `other_model` operation and the
manifest fields, with no key anywhere. Nothing here calls an outside service.
"""
import copy
import json
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
FIELDS = ["at", "tool", "adapter", "sent", "result", "effect"]


def validator():
    schemas = [json.loads(p.read_text()) for p in SCHEMAS.glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / "run-record.json").read_text())
    jsonschema.Draft202012Validator.check_schema(s)
    return jsonschema.Draft202012Validator(s, registry=registry), s


def example():
    v, s = validator()
    ex = copy.deepcopy(next(e for e in s["examples"] if e.get("other_model_calls")))
    return v, ex


def test_a_filled_example_validates():
    v, ex = example()
    v.validate(ex)
    (call,) = ex["other_model_calls"]
    assert set(call) == set(FIELDS)


@pytest.mark.parametrize("field", FIELDS)
def test_each_entry_needs_field(field):
    v, ex = example()
    del ex["other_model_calls"][0][field]
    assert not v.is_valid(ex)


@pytest.mark.parametrize("change", [
    {"effect": "not-an-id"}, {"sent": ""}, {"adapter": "Example Provider"}, {"at": "today"},
    {"tool": "Second Opinion"}, {"cost": 3},
])
def test_bad_entry_refused(change):
    v, ex = example()
    ex["other_model_calls"][0].update(change)
    assert not v.is_valid(ex)


def cli_section():
    cli = (ROOT / "docs" / "cli.md").read_text()
    assert "| `ask-model` | `nslib.other_model`; exit 9 until it is built | S9 (other-model T2) |" in cli
    return cli.split("### ask-model (S9)")[1].split("\n### ")[0]


def test_cli_lists_ask_model_with_its_exit_codes():
    sec = cli_section()
    assert "`ask-model --tool NAME --prompt-file F --run RUN_ID [--lead-number N]`" in sec
    assert "Exit 9 until other-model T2 builds it." in sec
    assert "exits 4 with `blocked: tool:<name>:down`" in sec
    assert sec.count("Exit 3") >= 3 and "Exit 2" in sec


def test_cli_steps_come_in_the_designed_order():
    sec = cli_section()
    order = [sec.index(f"**{step}.**") for step in ("Grant", "Prompt", "Effect steps", "Run record")]
    assert order == sorted(order)
    assert "Workers, reviewers, helpers and the orchestrator never call it" in sec
    assert "ships off" in sec


def test_adapters_describes_the_operation_and_manifest_with_no_key():
    text = (ROOT / "docs" / "adapters.md").read_text()
    sec = text.split("## other_model")[1].split("\n## ")[0]
    assert "`request(prompt, options) -> answer`" in sec
    for field in ("api_host", "key_as_network_secret", "spending_cap", "reached_via"):
        assert f"`{field}`" in sec, field
    assert "never reads it" in sec and "effect's done step" in sec
    schema = json.loads((ROOT / "schemas" / "adapters" / "other-model.schema.json").read_text())
    assert set(schema["properties"]["capabilities"]["properties"]) == {
        "api_host", "key_as_network_secret", "spending_cap", "reached_via"}
