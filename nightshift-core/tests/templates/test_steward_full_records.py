"""S11 T1: the full steward's contracts (steward-full v1, acceptance check 1).

docs/formats.md, docs/cli.md and docs/adapters.md describe AUDIT.md, `audit build`, the five new
checks, `auto_after`, `proposals_per_week`, the proposal and cleanup forms and the four read-only
code host operations; the config, code host, steward report and weekly review schemas accept them.
Nothing here builds or runs them.
"""
import copy
import json
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
READ_OPS = ["list_branches", "list_drafts", "search_code", "commits_by_path"]
NEW_CHECKS = ["stale-docs", "handovers", "tool-grants", "plans-store", "cleanups"]
NEW_PARTS = ["What keeps going wrong", "Actions proposed for auto", "Cleanups"]


def registry():
    files = list((ROOT / "schemas").rglob("*.json")) + [ROOT / "registry" / "effect.schema.json"]
    docs = [json.loads(p.read_text()) for p in files]
    return referencing.Registry().with_resources(
        [(d["$id"], referencing.Resource.from_contents(d)) for d in docs if "$id" in d])


def validator(rel):
    schema = json.loads((ROOT / "schemas" / rel).read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator({"$ref": schema["$id"]}, registry=registry()), schema


def section(text, heading, level="## "):
    return text.split(heading, 1)[1].split("\n" + level, 1)[0]


# --------------------------------------------------------------------------
# Code host: four read-only operations


def test_code_host_schema_and_adapters_md_list_the_four_read_operations():
    v, schema = validator("adapters/code-host.schema.json")
    ops = schema["properties"]["operations"]["items"]["enum"]
    assert all(op in ops for op in READ_OPS)
    sec = section((DOCS / "adapters.md").read_text(), "## code_host")
    for op in READ_OPS:
        assert f"| `{op}` |" in sec, op
        assert f"can't run: code host has no {op}" in sec, op
    assert "only read: they change nothing on the code host" in sec


def test_a_manifest_may_list_the_read_operations():
    v, _ = validator("adapters/code-host.schema.json")
    man = {"adapter": "example-host", "role": "code_host", "version": "0.1.0", "summary": "An example.",
           "operations": ["open_pr", "pr_state", *READ_OPS],
           "capabilities": {"merge_methods": ["merge"], "deploy_event": None, "protected_branches": True,
                            "app_scope": "selected", "pr_watch": False, "reached_via": "api"}}
    v.validate(man)
    bad = copy.deepcopy(man)
    bad["operations"].append("delete_branch")
    assert list(v.iter_errors(bad))  # no deleting operation exists


# --------------------------------------------------------------------------
# Config: auto_after and proposals_per_week


def test_the_two_settings_have_their_defaults_and_merge_rules():
    defs = json.loads((ROOT / "schemas/config/definition.schema.json").read_text())["$defs"]
    auto = defs["auto_after"]
    assert auto["default"] == {"runs": 10, "days": 30} and auto["x-merge"] == "merge"
    assert auto["properties"]["runs"]["x-merge"] == "replace"  # a lower count loosens: the owner decides
    assert auto["properties"]["days"]["x-merge"] == "down"
    ppw = defs["proposals_per_week"]
    assert (ppw["default"], ppw["x-merge"]) == (5, "down")


@pytest.mark.parametrize("rel,base", [
    ("config/factory.schema.json", {"factory": "example-site"}),
])
def test_a_factory_definition_accepts_the_settings_and_refuses_bad_values(rel, base):
    v, _ = validator(rel)
    v.validate({**base, "auto_after": {"runs": 12, "days": 20}, "proposals_per_week": 3})
    for bad in ({"auto_after": {"runs": 0, "days": 30}}, {"auto_after": {"runs": 10, "weeks": 4}},
                {"proposals_per_week": -1}):
        assert list(v.iter_errors({**base, **bad})), bad


def test_the_factory_type_schema_takes_them_too():
    props = json.loads((ROOT / "schemas/config/factory-type.schema.json").read_text())["properties"]
    assert props["auto_after"] == {"$ref": "definition.schema.json#/$defs/auto_after"}
    assert props["proposals_per_week"] == {"$ref": "definition.schema.json#/$defs/proposals_per_week"}
    config = (DOCS / "config.md").read_text()
    assert "`proposals_per_week`, `auto_after`" in config and "a lower count is a loosening" in config


# --------------------------------------------------------------------------
# Steward report and weekly review


def test_the_steward_report_example_carries_proposals_and_auto_proposals():
    v, schema = validator("records/steward-report.json")
    ex = copy.deepcopy(schema["examples"][0])
    v.validate(ex)
    (p,) = ex["proposals"]
    assert set(p) == {"what", "factory", "intake", "source", "trust"} and p["trust"] == "untrusted"
    assert all(":" in k for k in ex["counts_per_action"])
    assert {c["check"] for c in ex["checks"]} & set(NEW_CHECKS)
    for missing in ("source", "trust"):
        bad = copy.deepcopy(ex)
        del bad["proposals"][0][missing]
        assert list(v.iter_errors(bad)), missing
    bad = copy.deepcopy(ex)
    bad["counts_per_action"] = {"merge_code_pr": 3}  # a streak is per factory
    assert list(v.iter_errors(bad))


def test_the_weekly_review_gains_three_parts_in_order():
    _, schema = validator("records/weekly-review.json")
    assert schema["x-parts"][-3:] == NEW_PARTS
    text = (DOCS / "formats.md").read_text()
    sec = section(text, "## Daily report and weekly review")
    order = [sec.index(f"**{part}**") for part in ["Rules that keep being broken", *NEW_PARTS]]
    assert order == sorted(order)
    assert "**Rules that keep being broken** (approval rules suspended or revoked);" in sec


# --------------------------------------------------------------------------
# formats.md and cli.md


def test_formats_describes_audit_auto_proposals_and_cleanups():
    text = (DOCS / "formats.md").read_text()
    assert "In the core, `proposals` is always empty" not in text
    assert "| Audit | `AUDIT.md` | the steward, by `audit build` |" in text
    sec = section(text, "## The steward's proposals, audit and cleanups")
    for heading in ("### AUDIT.md", "### Moving an action to auto", "### Work proposals", "### Cleanups"):
        assert heading in sec, heading
    assert "listed as unreadable" in sec and "archive/" in sec
    assert "`propose auto: <factory> <action>`" in sec and "Once per streak" in sec
    assert "`never_auto`, unverifiable or without an undo" in sec
    assert "only the owner's approval of that change moves it" in sec
    assert "`proposals_per_week` (default 5)" in sec and "never proposed again" in sec
    assert "no agent and no command deletes a branch or draft" in sec
    assert "Run records and the ledger are never moved or deleted" in sec


def test_cli_lists_audit_build_and_the_new_checks_without_exit_9():
    text = (DOCS / "cli.md").read_text()
    assert "| `audit build` | `nslib.audit` | S11 (steward-full T2) |" in text
    sec = section(text, "### steward and index", "### ")
    for name in NEW_CHECKS:
        assert f"- `{name}`:" in sec, name
    assert "`audit build`\nWriter: steward." in sec
    assert "`auto_proposals`" in sec and "`proposals`" in sec
    assert "It deletes nothing" in sec
    assert "exit 9 until" not in sec.lower()
