"""S2 T1: the flow and releases records, the numbered ledger kind and their cli contract.

The examples validate with the jsonschema package (docs/formats.md, "Checking a record"), and the
cases the schemas must refuse are refused. docs/cli.md lists flow, releases and `number give P`.
"""
import copy
import json
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
STAGES = ["in", "triage", "queue", "plan", "build", "review", "waiting_on_owner", "live"]


def validator(name):
    schemas = [json.loads(p.read_text()) for p in SCHEMAS.glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / f"{name}.json").read_text())
    jsonschema.Draft202012Validator.check_schema(s)
    return jsonschema.Draft202012Validator(s, registry=registry), s


def refused(v, record):
    return list(v.iter_errors(record))


@pytest.mark.parametrize("name", ["flow", "releases"])
def test_new_schema_has_valid_example(name):
    v, s = validator(name)
    assert s["examples"], f"{name}: no example"
    for ex in s["examples"]:
        v.validate(ex)
    assert s["x-path"] == f"status/{name}.json" and s["x-writer"] == "the orchestrator"


def test_flow_has_eight_stages_for_all_and_each_factory():
    v, s = validator("flow")
    ex = s["examples"][0]
    assert list(ex["stages"]) == STAGES
    for view in ex["factories"].values():
        assert list(view["stages"]) == STAGES
    # the stage keys match the config's stage_wait_limits, plus live
    limits = json.loads((ROOT / "schemas/config/nightshift.schema.json").read_text())["$defs"]["stage_wait_limits"]
    assert set(limits["properties"]) == set(STAGES) - {"live"}


def test_flow_refuses_a_missing_stage_field_or_unknown_stage():
    v, s = validator("flow")
    ex = s["examples"][0]
    bad = copy.deepcopy(ex)
    del bad["stages"]["build"]["median"]
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    del bad["factories"]["development"]["stages"]["live"]
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["stages"]["blocked"] = bad["stages"]["build"]  # blocked is a flag, never a stage
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["bottleneck"] = "live"  # live is never the bottleneck by wait
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["stages"]["review"]["state"] = "yellow"
    assert refused(v, bad)
    ok = copy.deepcopy(ex)
    ok["bottleneck"] = None
    assert not refused(v, ok)


def test_releases_entry_rules():
    v, s = validator("releases")
    ex = s["examples"][0]
    first = ex["releases"][0]
    bad = copy.deepcopy(ex)
    bad["releases"][0]["number"] = "R-3"  # only P-numbers
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["releases"][0]["auto_policy"] = "a" * 64  # an approval or an auto policy, not both
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    del bad["releases"][0]["approval"]
    assert refused(v, bad)
    bad = copy.deepcopy(ex)
    bad["releases"][0]["check"]["state"] = "pending-check"
    assert refused(v, bad)
    for field in ("number", "effect", "title", "short", "kind", "factory", "done_at", "check", "undo",
                  "limits", "incident"):
        bad = copy.deepcopy(ex)
        del bad["releases"][0][field]
        assert refused(v, bad), field
    assert first["check"]["state"] == "waiting" and first["check"]["next_check_at"]


def test_numbered_event_is_defined():
    v, s = validator("ledger-event")
    assert "numbered" in s["properties"]["kind"]["enum"]
    ev = next(e for e in s["examples"] if e["kind"] == "numbered")
    v.validate(ev)
    for field in ("number", "effect_id"):
        bad = copy.deepcopy(ev)
        del bad[field]
        assert refused(v, bad), field
    bad = copy.deepcopy(ev)
    bad["number"] = "R-2"  # a numbered event gives P-numbers only
    assert refused(v, bad)
    # the release in the releases example is the effect this event numbers
    rel = validator("releases")[1]["examples"][0]["releases"][0]
    assert (rel["number"], rel["effect"]) == (ev["number"], ev["effect_id"])


def test_cli_lists_the_contract():
    cli = (ROOT / "docs" / "cli.md").read_text()
    assert "`number give P --for EFFECT_ID`" in cli
    assert "\n`flow`\n" in cli and "\n`releases`\n" in cli
    section = cli.split("### flow and releases (S2)", 1)[1].split("\n### ", 1)[0]
    assert "exit 9 until" in section and "numbered" in section
    for command in ("flow", "releases"):  # status/ has one writer, the orchestrator
        text = section.split(f"\n`{command}`\n", 1)[1].split("\n\n", 1)[0]
        assert text.startswith("Writer: orchestrator") and "Exit 3 for another role" in text, command
    stage2 = cli.split("### Stage 2 (exit 9 in the core)", 1)[1].split("\n### ", 1)[0]
    assert "`flow`" not in stage2 and "`releases`" not in stage2
    formats = (ROOT / "docs" / "formats.md").read_text()
    assert "| `numbered` |" in formats and "`status/flow.json`" in formats and "`status/releases.json`" in formats
