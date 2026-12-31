"""learning T4: doc edits in the daily report and the weekly review (acceptance check 4), with a fixed clock.

The daily report lists at most 5 doc edits in the spec's order, outside the 15-line limit and never cut; an
edit unanswered for 7 days is dropped and listed in the weekly review; a rejected edit is never shown again
(it comes back only as a new draft with a new origin); a weekly factory's edits come on the weekly review's day.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from nslib import records, report

from test_daily import Project  # the same made-up project

NOW = datetime(2026, 12, 30, 9, 0, tzinfo=timezone.utc)  # a Wednesday
ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas" / "records"
DOC = "factories/website/context/guidelines.md"


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(**kw):
    return iso(NOW - timedelta(**kw))


def edit(p, n, place=None, factory="website", state="open", first_shown=None, written=None, doc=DOC, **extra):
    eid = f"steward-20261229T{n:06d}Z-de{n:02d}"
    fields = {"id": eid, "number": f"L-{n}", "factory": factory, "doc": doc, "doc_kind": "reference",
              "place": place or f"[R-{n}]", "action": "reword", "old": f"Old rule {n}.", "new": f"New rule {n}.",
              "why": f"Seen in review {n}", "origins": [f"web-lead-20261228T{n:06d}Z-ls{n:02d}"], "state": state,
              "first_shown": first_shown, "written_at": written or ago(hours=10, minutes=-n), "role": "steward",
              **extra}
    p.md(f"lessons/2026-12/{eid}.md", fields)
    return p.root / f"lessons/2026-12/{eid}.md"


def sightings(p, counts):
    p.json("lessons/seen.json", {"places": [
        {"doc": DOC, "place": place, "sightings": c, "first_seen": ago(days=3), "last_seen": ago(days=1),
         "lessons": [f"web-lead-20261228T00000{i}Z-ls0{i}" for i in range(c)]} for place, c in counts.items()]})


def daily(root, now=NOW, *argv):
    out = report.cli(["daily", *argv], records.make_ctx(root, role="steward", now=now, command="report daily"))
    fields, body = records.read(root / out["path"])
    return out, fields, body


def weekly(root, now, *argv):
    out = report.cli(["weekly", *argv], records.make_ctx(root, role="steward", now=now, command="report weekly"))
    fields, body = records.read(root / out["path"])
    return out, fields, body


def part(body, name):
    head = f"## {name}\n"
    if head not in body:
        return []
    return [x for x in body.split(head, 1)[1].split("\n## ", 1)[0].splitlines() if x.startswith("- ")]


def numbers(lines):
    return [x.split()[1] for x in lines]


def validator(name):
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(f.read_text()) for f in SCHEMAS.glob("*.json")]
    reg = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / f"{name}.json").read_text())
    return jsonschema.Draft202012Validator(s, registry=reg), s


def config(p, extra=""):
    (p.root / "nightshift.yaml").write_text(
        "time_zone: UTC\nsteward: '07:00'\ndaily_report: '09:00'\nfactories: [website, content]\n" + extra)


@pytest.fixture
def p(ns_root):
    return Project(ns_root)


# --------------------------------------------------------------------------
# At most 5, in the spec's order


def test_at_most_five_edits_in_the_spec_order(p):
    edit(p, 1, first_shown=ago(days=3))  # shown before: oldest first_shown first
    edit(p, 2, first_shown=ago(days=1))
    edit(p, 3, written=ago(hours=9))  # most sightings
    edit(p, 4, place="[R-40]", written=ago(hours=1))  # behind a rejected edit: first of the new drafts
    edit(p, 9, place="[R-40]", state="rejected", first_shown=ago(days=2))
    edit(p, 5, written=ago(hours=8))  # one sighting, older than 6
    edit(p, 6, written=ago(hours=7))
    edit(p, 7, written=ago(hours=6))  # no sightings
    sightings(p, {"[R-3]": 4, "[R-5]": 1, "[R-6]": 1, "[R-40]": 1})
    out, fields, body = daily(p.root)
    lines = part(body, report.EDITS)
    assert numbers(lines) == ["L-1", "L-2", "L-4", "L-3", "L-5"]
    assert fields["edits"] == out["edits"] == ["L-1", "L-2", "L-4", "L-3", "L-5"]
    assert fields["shown"][-5:] == ["L-1", "L-2", "L-4", "L-3", "L-5"]
    assert "L-9" not in fields["shown"] and "L-6" not in fields["shown"]
    assert lines[0] == f"- L-1 reword [R-1] in {DOC} (website): Seen in review 1"
    # The exact text the owner answers, and how to answer.
    block = body.split(f"## {report.EDITS}\n", 1)[1]
    assert "  - now: Old rule 1.\n  - new: New rule 1." in block
    assert 'Reply "accept L-n", "reject L-n" or "L-n: your wording".' in block
    # Doc edits is the last part, after Health.
    heads = [x[3:] for x in body.splitlines() if x.startswith("## ")]
    assert heads[-2:] == ["Health", report.EDITS]


def test_lesson_items_are_not_repeated_under_needs_you(p):
    edit(p, 2)
    p.request("L-2", "Doc edit to guidelines.md", kind="lesson")
    p.request("R-3", "A question")
    _, fields, body = daily(p.root)
    assert numbers(part(body, "Needs you")) == ["R-3"]
    assert numbers(part(body, report.EDITS)) == ["L-2"]
    assert fields["shown"] == ["R-3", "L-2"]


def test_edits_are_outside_the_15_lines_and_never_cut(p):
    for i in range(25):
        p.event("done", short=f"Thing {i} done", factory="website")
    for n in range(1, 6):
        edit(p, n)
    out, fields, body = daily(p.root)
    assert out["cut"]  # the other parts were cut to the limit
    assert fields["lines"] <= report.LIMIT
    assert fields["lines"] == sum(len([x for x in body.split(f"## {n}\n", 1)[1].split("\n## ", 1)[0].splitlines()
                                       if x.startswith(("- ", "  - "))]) if f"## {n}\n" in body else 0
                                  for n in report.PARTS[1:])  # a plan's lines are indented under it
    assert numbers(part(body, report.EDITS)) == ["L-1", "L-2", "L-3", "L-4", "L-5"]
    block = body.split(f"## {report.EDITS}\n", 1)[1]
    assert block.count("  - now: ") == 5 and block.count("  - new: ") == 5 and "more" not in block
    v, _ = validator("daily-report")
    v.validate(fields)


def test_a_quiet_day_with_an_edit_is_not_one_line(p):
    edit(p, 1)
    _, fields, body = daily(p.root)
    assert report.EMPTY_DAY not in body
    assert numbers(part(body, report.EDITS)) == ["L-1"]
    assert fields["edits"] == ["L-1"]


def test_first_shown_is_set_once_and_no_other_field_changes(p):
    path = edit(p, 1)
    before, _ = records.read(path)
    _, fields, _ = daily(p.root)
    after, _ = records.read(path)
    assert after["first_shown"] == fields["written_at"]
    assert {k: v for k, v in after.items() if k != "first_shown"} == {k: v for k, v in before.items()
                                                                       if k != "first_shown"}
    daily(p.root, NOW + timedelta(days=1))
    assert records.read(path)[0]["first_shown"] == fields["written_at"]  # set once


# --------------------------------------------------------------------------
# 7 days unanswered: dropped, and listed in the weekly review


def test_an_edit_unanswered_for_7_days_is_dropped(p):
    old = edit(p, 1, first_shown=iso(NOW - timedelta(days=7)))
    young = edit(p, 2, first_shown=iso(NOW - timedelta(days=6, hours=-14)))  # the 24th, late: day 6
    out, fields, body = daily(p.root)
    assert out["dropped"] == ["L-1"]
    assert records.read(old)[0]["state"] == "dropped"
    assert records.read(young)[0]["state"] == "open"
    assert numbers(part(body, report.EDITS)) == ["L-2"] and "L-1" not in fields["shown"]
    # A later report doesn't bring it back.
    _, fields, _ = daily(p.root, NOW + timedelta(days=1))
    assert "L-1" not in fields["shown"]


def test_an_answered_edit_is_neither_shown_nor_dropped(p):
    path = edit(p, 1, first_shown=ago(days=8))
    edit(p, 2, first_shown=ago(days=1))
    p.event("doc-edit", number="L-1", action="accepted")
    p.event("doc-edit", number="L-2", action="rejected")
    out, fields, body = daily(p.root)
    assert out["dropped"] == [] and records.read(path)[0]["state"] == "open"
    assert report.EDITS not in body and fields["edits"] == []


def test_the_weekly_review_lists_the_dropped_edits_of_its_week(p):
    # Monday 4 January 2027: the review of 2026-W53 (28 Dec to 3 Jan).
    monday = datetime(2027, 1, 4, 10, 0, tzinfo=timezone.utc)
    edit(p, 1, first_shown="2026-12-23T09:00:05Z")  # dropped by the daily report of 30 Dec
    daily(p.root)
    edit(p, 2, first_shown="2026-12-27T09:00:05Z")  # due on 3 Jan; no daily report ran: the review drops it
    edit(p, 3, state="dropped", first_shown="2026-12-14T09:00:05Z")  # dropped in an earlier week
    edit(p, 4, first_shown="2026-12-29T09:00:05Z")  # due on 5 Jan, still open
    out, fields, body = weekly(p.root, monday)
    lines = part(body, report.DROPPED)
    assert numbers(lines) == ["L-1", "L-2"]
    assert fields["dropped"] == out["dropped"] == ["L-1", "L-2"]
    assert lines[0].endswith("unanswered since 2026-12-23; it comes back when its lesson is seen again")
    heads = [x[3:] for x in body.splitlines() if x.startswith("## ")]
    assert heads[-1] == report.DROPPED
    assert records.read(p.root / "lessons/2026-12/steward-20261229T000004Z-de04.md")[0]["state"] == "open"
    v, _ = validator("weekly-review")
    v.validate(fields)


# --------------------------------------------------------------------------
# A rejected edit returns only with a new origin


def test_a_rejected_edit_is_never_shown_again(p):
    edit(p, 1, state="rejected", first_shown=ago(days=1))
    edit(p, 2, state="rejected")  # rejected before any report showed it
    _, fields, body = daily(p.root)
    assert report.EDITS not in body and fields["edits"] == []
    # The place comes back only as a new draft (a new origin), and then first among the new drafts.
    edit(p, 3, written=ago(hours=1))
    edit(p, 4, place="[R-1]", written=ago(minutes=30),
         origins=["orchestrator-20261230T080000Z-ls44"])
    sightings(p, {"[R-3]": 5, "[R-1]": 1})
    _, fields, _ = daily(p.root, NOW + timedelta(minutes=1))
    assert fields["edits"] == ["L-4", "L-3"]


# --------------------------------------------------------------------------
# A weekly factory's edits come on the weekly review's day


def weekly_factory(p):
    (p.root / "factories/content/factory.yaml").write_text("factory: content\nlessons: weekly\n")


@pytest.mark.parametrize("review, shown", [("Wed 08:00", True), ("Thu 08:00", False)])
def test_a_weekly_factory_shows_its_edits_on_the_review_day(p, review, shown):
    weekly_factory(p)
    config(p, f"weekly_review: '{review}'\n")
    content = edit(p, 1, factory="content", doc="factories/content/context/voice.md")
    edit(p, 2)  # a daily factory's
    edit(p, 3, factory=None, doc="principles.md", doc_kind="principles")  # project-wide: daily
    _, fields, _ = daily(p.root)
    assert fields["edits"] == (["L-1", "L-2", "L-3"] if shown else ["L-2", "L-3"])
    assert (records.read(content)[0]["first_shown"] is not None) is shown


def test_a_weekly_factory_without_weekly_review_shows_on_monday(p):
    weekly_factory(p)
    edit(p, 1, factory="content", doc="factories/content/context/voice.md")
    _, fields, _ = daily(p.root)  # Wednesday
    assert fields["edits"] == []
    monday = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)
    _, fields, _ = daily(p.root, monday)
    assert fields["edits"] == ["L-1"]


def test_a_weekly_factory_edit_is_dropped_on_its_next_review_day(p):
    weekly_factory(p)
    config(p, "weekly_review: 'Wed 08:00'\n")
    path = edit(p, 1, factory="content", doc="factories/content/context/voice.md")
    daily(p.root)
    out, fields, _ = daily(p.root, NOW + timedelta(days=7, seconds=-30))  # a week on, a little earlier
    assert out["dropped"] == ["L-1"] and fields["edits"] == []
    assert records.read(path)[0]["state"] == "dropped"


# --------------------------------------------------------------------------
# Schemas and docs


def test_the_schemas_hold_the_edits_fields():
    v, s = validator("daily-report")
    assert s["x-after-parts"] == [report.EDITS] and "edits" not in s["required"]
    ex = dict(s["examples"][0])
    v.validate(ex)
    assert set(ex["edits"]) <= set(ex["shown"])
    for bad in (["L-1"] * 2, [f"L-{i}" for i in range(1, 7)], ["R-1"], ["L-0"]):
        assert list(v.iter_errors({**ex, "edits": bad})), bad
    v, s = validator("weekly-review")
    assert s["x-after-parts"] == [report.DROPPED] and "dropped" not in s["required"]
    ex = dict(s["examples"][0])
    v.validate(ex)
    for bad in (["L-1", "L-1"], ["R-2"]):
        assert list(v.iter_errors({**ex, "dropped": bad})), bad


def test_formats_and_cli_describe_the_edits():
    formats = (ROOT / "docs" / "formats.md").read_text()
    sec = formats.split("## Daily report and weekly review", 1)[1].split("\n## ", 1)[0]
    assert "9. **Doc edits**" in sec and "at most 5" in sec and "outside the 25 lines and never cut" in sec
    assert "**Doc edits dropped**" in sec and "Doc edits dropped is added by S10" not in sec
    learning = formats.split("## Learning", 1)[1].split("\n## ", 1)[0]
    assert "`first_shown` and `dropped` are mirror fields that the daily report sets, like `state`" in learning
    assert "stay the record of what was shown" in learning
    cli = (ROOT / "docs" / "cli.md").read_text()
    sec = cli.split("### report (S5)", 1)[1].split("\n### ", 1)[0]
    assert "`edits` (the L-numbers shown under Doc edits), `dropped`" in sec
    assert "Doc edits dropped" in sec
