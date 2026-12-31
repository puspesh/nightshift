"""core-follow-ups-2 T3: goal readings carry `reason` and `fix` (acceptance check 3).

They validate in a lead's status.json and in a run record's goal_readings, the weekly review prints
them, and lead.md and formats.md say when they are filled and that values are in the target's unit.
"""
import json
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
SKILL = CORE / "skill" / "nightshift-core"
SCHEMAS = CORE / "schemas" / "records"
sys.path.insert(0, str(CORE / "tests" / "report"))

READING = {"goal": "G1", "value": 3, "target": 4, "measured_at": "2026-12-30T08:00:00Z", "source": "analytics",
           "reason": "two posts slipped", "fix": "move one writer to posts"}


def validator(name):
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(x.read_text()) for x in SCHEMAS.glob("*.json")]
    reg = referencing.Registry().with_resources([(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / f"{name}.json").read_text())
    return jsonschema.Draft202012Validator(s, registry=reg), json.loads(json.dumps(s["examples"][0]))


@pytest.mark.parametrize("name,key", [("status", "goals"), ("run-record", "goal_readings")])
def test_a_reading_with_reason_and_fix_validates(name, key):
    v, data = validator(name)
    reading = dict(READING) if name == "status" else {k: v_ for k, v_ in READING.items()}
    if name == "status":
        reading["pace_needed"] = None
    data[key] = [reading]
    v.validate(data)
    for bad in ("", "x" * 201, 3):
        data[key] = [{**reading, "reason": bad}]
        assert list(v.iter_errors(data)), bad
        data[key] = [{**reading, "fix": bad}]
        assert list(v.iter_errors(data)), bad


@pytest.mark.parametrize("name,key", [("status", "goals"), ("run-record", "goal_readings")])
def test_both_stay_optional(name, key):
    v, data = validator(name)
    reading = {k: v_ for k, v_ in READING.items() if k not in ("reason", "fix")}
    data[key] = [reading]
    v.validate(data)


def test_the_run_record_template_names_them():
    text = (SKILL / "templates" / "records" / "run-record.md").read_text()
    line = next(l for l in text.splitlines() if l.startswith("goal_readings:"))
    assert "reason" in line and "fix" in line


def test_the_weekly_review_prints_them_from_a_status_file(ns_root):
    from test_daily import Project
    from test_weekly import part, run
    p = Project(ns_root)
    p.targets("website", {"G1": ">= 4"})
    p.status("website", goals=[{**READING, "measured_at": "2026-12-30T12:00:00Z"}])
    _, _, body = run(p.root)
    assert part(body, "Goals") == ["- website G1: 3 this week against >= 4, off track; reason: two posts slipped; "
                                   "fix: move one writer to posts"]


def test_lead_md_says_when_to_fill_them_and_the_unit_once():
    text = (SKILL / "roles" / "lead.md").read_text()
    assert "fill its `reason` and `fix`" in text and "unit of its `target`" in text
    assert text.count("unit of its `target`") == 1
    assert "`since`" in text


def test_formats_md_describes_the_three_fields_once():
    text = (CORE / "docs" / "formats.md").read_text()
    assert text.count("may carry `reason` and `fix`") == 1
    assert "A plan row's optional `since`" in text
