"""S5 T1: the daily report and weekly review records, and their cli contract (acceptance check 1).

The examples validate with the jsonschema package (docs/formats.md, "Checking a record"), the cases
the schemas must refuse are refused, and docs/formats.md and docs/cli.md describe both.
"""
import copy
import json
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
DAILY_PARTS = ["Needs you", "Done since the last report", "In progress", "At risk or blocked", "Bottleneck", "Goals", "Next",
               "Health"]
WEEKLY_PARTS = ["Needs you", "Goals", "Expired and parked", "Rules that keep being broken", "What keeps going wrong",
                "Actions proposed for auto", "Cleanups"]


def validator(name):
    schemas = [json.loads(p.read_text()) for p in SCHEMAS.glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / f"{name}.json").read_text())
    jsonschema.Draft202012Validator.check_schema(s)
    return jsonschema.Draft202012Validator(s, registry=registry), s


def refused(v, record):
    return list(v.iter_errors(record))


@pytest.fixture(scope="module")
def daily():
    return validator("daily-report")


@pytest.fixture(scope="module")
def weekly():
    return validator("weekly-review")


@pytest.mark.parametrize("name, parts", [("daily-report", DAILY_PARTS), ("weekly-review", WEEKLY_PARTS)])
def test_examples_validate_and_name_the_steward_and_the_parts(name, parts):
    v, s = validator(name)
    assert s["examples"]
    for ex in s["examples"]:
        v.validate(ex)
        assert ex["role"] == "steward"
    assert s["x-writer"].startswith("the steward") and s["x-parts"] == parts
    assert "as written" in s["description"]  # the orchestrator posts it as written


def example(s, i=0):
    return copy.deepcopy(s["examples"][i])


def test_daily_front_matter_fields(daily):
    v, s = daily
    assert set(s["required"]) == {"date", "since", "shown", "status_ages", "steward_run", "lines"}
    for field in s["required"]:
        rec = example(s)
        del rec[field]
        assert refused(v, rec), field


@pytest.mark.parametrize("bad", ["P-3", "R3", "r-3", "R-x"])
def test_shown_holds_only_r_and_l_numbers(daily, bad):
    v, s = daily
    rec = example(s)
    rec["shown"] = ["R-1", bad]
    assert refused(v, rec)
    rec["shown"] = ["R-1", "R-1"]
    assert refused(v, rec)  # each number once


def test_the_15_line_limit_and_one_line_day(daily):
    v, s = daily
    rec = example(s)
    rec["lines"] = 26  # 25 lines since core-follow-ups-5 (D2)
    assert refused(v, rec)
    rec["lines"] = 0
    assert refused(v, rec)
    one = example(s, 1)
    assert one["lines"] == 1 and one["shown"] == []  # "Nothing needs you; all factories green"


def test_status_age_is_seconds_or_unknown(daily):
    v, s = daily
    rec = example(s)
    for bad in (-1, "stale", 1.5, None):
        rec["status_ages"] = {"website": bad}
        assert refused(v, rec), bad
    rec["status_ages"] = {"Website": 10}
    assert refused(v, rec)  # a factory name


def test_steward_run_result(daily):
    v, s = daily
    rec = example(s)
    rec["steward_run"]["result"] = "passed"
    assert refused(v, rec)
    rec["steward_run"] = {"report": None, "run_at": None, "result": "none"}
    v.validate(rec)
    rec["steward_run"]["extra"] = 1
    assert refused(v, rec)


@pytest.mark.parametrize("week, ok", [("2026-W53", True), ("2027-W01", True), ("2027-W00", False),
                                      ("2027-W54", False), ("2027-1", False)])
def test_weekly_week_form(weekly, week, ok):
    v, s = weekly
    rec = example(s)
    rec["week"] = week
    assert (not refused(v, rec)) is ok


def test_weekly_shows_only_r_numbers(weekly):
    v, s = weekly
    rec = example(s)
    rec["shown"] = ["L-2"]
    assert refused(v, rec)
    for field in s["required"]:
        rec = example(s)
        del rec[field]
        assert refused(v, rec), field


def section(text, heading):
    return text.split(heading, 1)[1].split("\n## ", 1)[0]


def test_formats_describes_both_once_in_order():
    text = (ROOT / "docs" / "formats.md").read_text()
    sec = section(text, "## Daily report and weekly review")
    assert "posts each in the project chat as written" in sec
    positions = [sec.index(f"**{p}**") for p in DAILY_PARTS]
    assert positions == sorted(positions)
    for p in WEEKLY_PARTS:
        assert f"**{p}**" in sec.split("**Weekly review**")[1]
    assert "25 lines" in sec and "Never cut" in sec and "`shown`" in sec
    assert text.count("## Daily report and weekly review") == 1
    assert "`daily-report.json`" in text and "`weekly-review.json`" in text


def test_cli_lists_report_daily_and_weekly():
    cli = (ROOT / "docs" / "cli.md").read_text()
    sec = section(cli, "### report (S5)")
    assert "`report daily [--date D]`" in sec and "`report weekly [--week W]`" in sec
    assert "until daily-report T2" not in cli and "until daily-report T3" not in cli  # both are built
    assert sec.count("Writer: steward.") == 2
    assert "`report daily`, `report weekly` | `nslib.report`" in cli
    stage2 = section(cli, "### Stage 2 (exit 9 in the core)")
    assert "report" not in stage2
