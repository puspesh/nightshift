"""core-follow-ups T3 (acceptance check 4): records the code writes are described by their schemas.

The steward report's `since`, `to_confirm` and `confirmed` validate, and `confirmed` holds approval
event ids only: the schema checks the id form and `steward run --from` refuses an id that isn't an
approval event. A setup step's `check` validates, and `setup todos` reads it. docs/formats.md describes
both. Every value is made up.
"""
import copy
import json
import sys
from pathlib import Path

import pytest

from nslib import UsageError, records, steward
from nslib import validate as nsvalidate

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "apply"))  # the setup to-dos project helpers live there
from apply_helpers import ok  # noqa: E402
from test_change_path import files, init_project, new_factory  # noqa: E402,F401 (files is a fixture)

APPROVAL = "orchestrator-20261230T093000Z-a1b2"
ANSWER = "orchestrator-20261230T094000Z-c3d4"


def registry():
    files = list((ROOT / "schemas").rglob("*.json")) + [ROOT / "registry" / "effect.schema.json"]
    docs = [json.loads(p.read_text()) for p in files]
    return referencing.Registry().with_resources(
        [(d["$id"], referencing.Resource.from_contents(d)) for d in docs if "$id" in d])


def validator(rel):
    schema = json.loads((ROOT / "schemas" / rel).read_text())
    return jsonschema.Draft202012Validator({"$ref": schema["$id"]}, registry=registry()), schema


def report():
    v, schema = validator("records/steward-report.json")
    return v, copy.deepcopy(schema["examples"][0])


def test_a_report_with_since_to_confirm_and_confirmed_validates():
    v, r = report()
    assert {"since", "to_confirm", "confirmed"} <= set(r)
    v.validate(r)
    v.validate({**r, "since": None})  # the first run has no last run
    assert nsvalidate.schema_errors(r, "https://schemas.nightshift.invalid/records/steward-report.json") == []


@pytest.mark.parametrize("bad", [
    {"confirmed": ["card:example-card-1"]},  # a source, not an event id
    {"confirmed": [APPROVAL, APPROVAL]},
    {"to_confirm": [{"event": APPROVAL, "source": "card:x"}]},  # no path
    {"to_confirm": [{"event": APPROVAL, "source": "card:x", "path": "ledger/x.md", "extra": 1}]},
    {"since": "yesterday"},
])
def test_a_malformed_report_does_not_validate(bad):
    v, r = report()
    with pytest.raises(jsonschema.ValidationError):
        v.validate({**r, **bad})


def _event(root, eid, kind):
    path = root / "ledger" / "2026-12" / f"{eid}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{records.dump_yaml({'id': eid, 'kind': kind})}---\n")


def _own(tmp_path, confirmed):
    p = tmp_path / "own.md"
    p.write_text(f"---\n{records.dump_yaml({'confirmed': confirmed})}---\n")
    return p


def test_confirmed_holds_approval_events_only(tmp_path):
    root = tmp_path / "nightshift"
    _event(root, APPROVAL, "approval")
    _event(root, ANSWER, "answer")
    assert steward.load_own(_own(tmp_path, [APPROVAL]), root)["confirmed"] == [APPROVAL]
    for wrong in ([APPROVAL, ANSWER], ["orchestrator-20261230T095000Z-e5f6"]):  # another kind; no such event
        with pytest.raises(UsageError, match="only approval events"):
            steward.load_own(_own(tmp_path, wrong), root)
    with pytest.raises(UsageError, match="not a nightshift id"):
        steward.load_own(_own(tmp_path, ["card:example-card-1"]), root)


STEP = {"id": "store-key", "text": "Store the key as a network secret.", "done_check": "The key is listed.",
        "check": {"path_exists": "secrets/listed.md"}}


@pytest.mark.parametrize("check", [{"path_exists": "secrets/listed.md"}, {"config_set": "services.task_store"},
                                   {"config_set": "factories/dev/factory.yaml:goals"}])
def test_a_setup_step_with_a_check_validates(check):
    step = {**STEP, "check": check}
    schema = json.loads((ROOT / "schemas/config/common.schema.json").read_text())
    sv = jsonschema.Draft202012Validator({"$ref": schema["$id"] + "#/$defs/setup_step"}, registry=registry())
    sv.validate(step)
    sv.validate({k: step[k] for k in ("id", "text", "done_check")})  # check stays optional


@pytest.mark.parametrize("check", [{}, {"path_exists": "a", "config_set": "b"}, {"command": "ls"},
                                   {"path_exists": ""}, "path_exists: a"])
def test_a_setup_step_with_a_bad_check_does_not_validate(check):
    schema = json.loads((ROOT / "schemas/config/common.schema.json").read_text())
    sv = jsonschema.Draft202012Validator({"$ref": schema["$id"] + "#/$defs/setup_step"}, registry=registry())
    with pytest.raises(jsonschema.ValidationError):
        sv.validate({**STEP, "check": check})


def test_setup_todos_read_a_declared_check(files, monkeypatch):  # noqa: F811
    from nslib import setup_todos
    root = init_project(files)
    new_factory(root, files)
    real = setup_todos.eff.factory_parts

    def parts(r, factory):
        out = real(r, factory)
        out["type"] = {**out["type"], "setup": {**(out["type"].get("setup") or {}), "service:code_host": [STEP]}}
        return out

    monkeypatch.setattr(setup_todos.eff, "factory_parts", parts)
    todo = next(t for t in ok(root, "orchestrator", "setup", "todos", "--factory", "dev")["todos"]
                if t["step"] == "store-key")
    assert todo["check"] == STEP["check"] and todo["check_passed"] is False
    assert todo["check_output"] == "secrets/listed.md is missing"
    (root / "secrets").mkdir()
    (root / "secrets" / "listed.md").write_text("listed\n")
    todo = next(t for t in ok(root, "orchestrator", "setup", "todos", "--factory", "dev")["todos"]
                if t["step"] == "store-key")
    assert todo["check_passed"] is True


def test_formats_describes_the_three_fields_and_the_setup_check_once():
    text = (ROOT / "docs" / "formats.md").read_text()
    report_bullet = next(line for line in text.splitlines() if line.startswith("- **Steward report.**"))
    for field in ("`since`", "`to_confirm`", "`confirmed`"):
        assert field in report_bullet
    assert text.count("- **Setup step.**") == 1
    step = next(line for line in text.splitlines() if line.startswith("- **Setup step.**"))
    assert "`path_exists" in step and "`config_set" in step
