"""S7 T1: the approval rule record, the `rule` ledger kind, approvals under a rule, and the rule contract.

Acceptance check 1 of approval-rules v1 for the schema, template and ledger fields (the change class
for rules/ is T2's). The examples validate with the jsonschema package (docs/formats.md, "Checking a
record"), and the cases the schemas must refuse are refused. docs/cli.md lists rule check and rule
suspend, which exit 9 until T2 builds them.
"""
import copy
import json
import re
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
TEMPLATE = ROOT / "skill" / "nightshift-core" / "templates" / "records" / "rule.md"
WHEN_KINDS = {"max_size", "touches_only", "no_new_effect_types", "inside_envelope", "trusted_input"}
EXCLUSIONS = {"plan_only", "no_product_decision", "no_policy_change", "trusted_input", "inside_envelope"}
RULE_ACTIONS = {"added", "changed", "suspended", "revoked"}


def validator(name):
    schemas = [json.loads(p.read_text()) for p in SCHEMAS.glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / f"{name}.json").read_text())
    jsonschema.Draft202012Validator.check_schema(s)
    return jsonschema.Draft202012Validator(s, registry=registry), s


def rule():
    v, s = validator("rule")
    return v, copy.deepcopy(s["examples"][0])


def events(kind, approved_by=None):
    v, s = validator("ledger-event")
    found = [copy.deepcopy(e) for e in s["examples"]
             if e["kind"] == kind and (approved_by is None or e.get("approved_by", "").startswith(approved_by))]
    assert found, f"no {kind} example"
    return v, found[0]


# --------------------------------------------------------------------------
# The rule record


def test_rule_example_validates_and_names_every_condition_kind():
    v, s = validator("rule")
    assert s["examples"]
    for ex in s["examples"]:
        v.validate(ex)
    kinds = {b["properties"]["kind"]["const"] for b in s["properties"]["when"]["items"]["oneOf"]}
    assert kinds == WHEN_KINDS
    assert {c["kind"] for c in s["examples"][0]["when"]} == WHEN_KINDS


@pytest.mark.parametrize("field", ["id", "role", "covers", "factories", "when", "reviewer", "sample",
                                   "expires", "status", "skill", "written_at"])
def test_rule_needs_field(field):
    v, ex = rule()
    del ex[field]
    assert not v.is_valid(ex)


@pytest.mark.parametrize("change", [
    {"id": "AR-0"}, {"id": "R-1"}, {"id": "ar-1"},
    {"factories": "every"}, {"factories": []}, {"factories": ["Example Content"]},
    {"when": []},
    {"when": [{"kind": "max_size", "value": "XL"}]},
    {"when": [{"kind": "touches_only", "value": []}]},
    {"when": [{"kind": "touches_only", "value": "posts/**"}]},
    {"when": [{"kind": "no_new_effect_types", "value": False}]},
    {"when": [{"kind": "inside_envelope", "value": "yes"}]},
    {"when": [{"kind": "trusted_input"}]},
    {"when": [{"kind": "factory_is", "value": "example-content"}]},  # never by a factory name
    {"when": [{"kind": "max_size", "value": "S", "note": "extra"}]},
    {"reviewer": "any"}, {"reviewer": None},
    {"sample": 0}, {"sample": "5"},
    {"expires": "2027-03-31T00:00:00Z"},
    {"status": "paused"},
])
def test_bad_rule_refused(change):
    v, ex = rule()
    assert not v.is_valid({**ex, **change})


@pytest.mark.parametrize("change", [
    {"factories": "all"},
    {"factories": ["example-content", "example-site"]},
    {"when": [{"kind": "max_size", "value": "M"}]},
    {"status": "suspended"}, {"status": "revoked"},
    {"sample": 1},
])
def test_good_rule_variants(change):
    v, ex = rule()
    v.validate({**ex, **change})


def test_rule_template_lists_its_fields():
    text = TEMPLATE.read_text()
    assert text.startswith("---\n")
    for field in ("id", "covers", "factories", "when", "reviewer", "sample", "expires", "status"):
        assert re.search(rf"^{field}: .*# required", text, re.M), field
    assert "change the owner approves" in text


# --------------------------------------------------------------------------
# The rule ledger kind


def test_ledger_has_the_rule_kind_with_its_actions():
    v, s = validator("ledger-event")
    assert "rule" in s["properties"]["kind"]["enum"]
    assert RULE_ACTIONS <= set(s["properties"]["action"]["enum"])
    (branch,) = [p for p in s["allOf"] if p.get("if", {}).get("properties", {}).get("kind", {}).get("const") == "rule"]
    assert set(branch["then"]["properties"]["action"]["enum"]) == RULE_ACTIONS
    v.validate(events("rule")[1])


@pytest.mark.parametrize("action, extra", [
    ("added", {"change": "orchestrator-20261230T150000Z-k2m4"}),
    ("changed", {"change": "orchestrator-20261230T150000Z-k2m4"}),
    ("suspended", {"reason": "a plan approved under it failed an acceptance check"}),
    ("revoked", {"reason": "the owner revoked it"}),
])
def test_each_rule_action_validates_with_its_field(action, extra):
    v, e = events("rule")
    e.pop("reason", None)
    v.validate({**e, "action": action, **extra})
    assert not v.is_valid({**e, "action": action})  # without its change or reason


@pytest.mark.parametrize("change", [
    {"action": "sent"},  # an announcement's action
    {"action": "lifted"},
    {"rule": "R-1"},
    {"rule": "AR-0"},
])
def test_bad_rule_event_refused(change):
    v, e = events("rule")
    assert not v.is_valid({**e, **change})


@pytest.mark.parametrize("field", ["action", "rule"])
def test_rule_event_needs_field(field):
    v, e = events("rule")
    del e[field]
    assert not v.is_valid(e)


def test_announcement_events_take_no_rule_action():
    v, e = events("announcement")
    v.validate(e)
    assert not v.is_valid({**e, "action": "suspended"})


# --------------------------------------------------------------------------
# Approvals under a rule


def test_approval_under_a_rule_lists_every_condition_and_exclusion():
    v, e = events("approval", "AR-")
    v.validate(e)
    names = {c["name"] for c in e["conditions"]}
    assert names == WHEN_KINDS | EXCLUSIONS | {"reviewer"}
    assert len(names) == len(e["conditions"])  # a name that is both a kind and an exclusion is listed once
    _, s = validator("ledger-event")
    assert set(s["properties"]["conditions"]["items"]["properties"]["name"]["enum"]) == names


@pytest.mark.parametrize("change", [
    {"for": "merge"},
    {"approved_by": "AR-x"},
    {"conditions": []},
    {"sampled": "yes"},
])
def test_bad_approval_under_a_rule_refused(change):
    v, e = events("approval", "AR-")
    assert not v.is_valid({**e, **change})


@pytest.mark.parametrize("field", ["conditions", "hashes", "request", "for"])
def test_approval_under_a_rule_needs_field(field):
    v, e = events("approval", "AR-")
    del e[field]
    assert not v.is_valid(e)


def test_a_failed_or_unknown_condition_is_refused():
    v, e = events("approval", "AR-")
    failed = copy.deepcopy(e)
    failed["conditions"][0]["result"] = "fail"
    assert not v.is_valid(failed)
    unknown = copy.deepcopy(e)
    unknown["conditions"].append({"name": "factory_is", "result": "pass", "evidence": "x"})
    assert not v.is_valid(unknown)
    no_evidence = copy.deepcopy(e)
    del no_evidence["conditions"][0]["evidence"]
    assert not v.is_valid(no_evidence)


def test_sampled_is_a_flag_on_approvals_under_a_rule():
    v, e = events("approval", "AR-")
    v.validate({**e, "sampled": True})


@pytest.mark.parametrize("extra", [{"sampled": False}, {"conditions": [{"name": "plan_only", "result": "pass", "evidence": "x"}]}])
def test_owner_approvals_carry_no_rule_fields(extra):
    v, e = events("approval", "AR-")
    owner = {k: x for k, x in e.items() if k not in ("conditions", "sampled")}
    owner["approved_by"] = "owner"
    v.validate(owner)
    assert not v.is_valid({**owner, **extra})


# --------------------------------------------------------------------------
# The contract in docs


def test_cli_lists_rule_check_and_rule_suspend():
    cli = (ROOT / "docs" / "cli.md").read_text()
    assert "| `rule check`, `rule suspend`, `rule revoke` | `nslib.rules` | S7 (approval-rules T2, T3) |" in cli
    section = cli.split("### rule (S7)")[1].split("\n### ")[0]
    assert "`rule check --rule AR-n --request ID`" in section
    assert "`rule suspend --rule AR-n --reason R --source S`" in section
    assert "`rule revoke --rule AR-n --source card:<id>|message:<id> --reason R`" in section
    assert section.count("Writer: orchestrator") == 3
    assert "exit 9 until approval-rules T2" not in section


def test_formats_describes_rules_and_their_events():
    text = (ROOT / "docs" / "formats.md").read_text()
    assert "| Approval rule | `rules/AR-<n>.md` |" in text and "`rule.json`" in text
    assert "| `rule` | the orchestrator |" in text
    section = text.split("## Approval rules")[1].split("\n## ")[0]
    for name in sorted(EXCLUSIONS | WHEN_KINDS):
        assert f"`{name}`" in section, name
    assert "only through a change the owner approves" in section
    assert "applies at once" in section
