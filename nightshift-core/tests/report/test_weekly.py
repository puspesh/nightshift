"""daily-report T3: ``report weekly`` (acceptance check 5), with a fixed clock."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import ns
from nslib import Refused, UsageError, records, report

from test_daily import Project  # the same made-up project

# Monday 4 January 2027, 10:00 UTC: the week that ended last is 2026-W53 (28 Dec to 3 Jan).
NOW = datetime(2027, 1, 4, 10, 0, tzinfo=timezone.utc)
SCHEMAS = report.Path(__file__).resolve().parents[2] / "schemas" / "records"


def at(day, hour=12):
    return datetime(2026, 12, 28, hour, 0, tzinfo=timezone.utc) + timedelta(days=day)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def ctx(root, role="steward", now=NOW):
    return records.make_ctx(root, role=role, now=now, command="report weekly")


def run(root, *argv, now=NOW):
    out = report.cli(["weekly", *argv], ctx(root, now=now))
    fields, body = records.read(root / out["path"])
    return out, fields, body


def part(body, name):
    head = f"## {name}\n"
    if head not in body:
        return []
    return [x for x in body.split(head, 1)[1].split("\n## ", 1)[0].splitlines() if x.startswith("- ")]


def validate(fields):
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(f.read_text()) for f in SCHEMAS.glob("*.json")]
    reg = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / "weekly-review.json").read_text())
    jsonschema.Draft202012Validator(s, registry=reg).validate(fields)


@pytest.fixture
def p(ns_root):
    return Project(ns_root)


def run_record(p, factory, rid, written, **fields):
    p.md(f"factories/{factory}/runs/{written[:7]}/{rid}.md", {"id": rid, "written_at": written, **fields})


def steward_report(p, day, flags):
    p.md(f"steward/{day}.md", {"id": f"steward-{day.replace('-', '')}T070000Z-st01", "run_at": f"{day}T07:00:00Z",
                               "flags": flags})


def busy_week(p):
    p.request("R-9", "Rename the blog section", urgency="whenever", since=iso(at(1)))
    p.request("R-15", "Pick a font", urgency="whenever", card="card-15", since=iso(at(0)))
    p.request("R-16", "Today item", urgency="today")
    p.targets("website", {"G1": ">= 4"})
    run_record(p, "website", "web-lead-20261229T120000Z-ru01", iso(at(1)), result="parked",
               result_note="waits on the owner's font choice",
               goal_readings=[{"goal": "G1", "value": 2, "measured_at": iso(at(1)), "source": "x"},
                              {"goal": "G1", "value": 3, "measured_at": iso(at(5)), "source": "x",
                               "reason": "two posts slipped", "fix": "move one writer to posts"}])
    p.event("expired", written=iso(at(2)), short="Approve the old banner", factory="website")
    p.event("rule", written=iso(at(3)), rule="AR-2", action="suspended", reason="a merge was undone")
    for d in ("2026-12-28", "2026-12-30", "2027-01-02"):
        steward_report(p, d, [{"check": "records", "what": "intake file misses its source"}])
    p.md("requests/steward-20261229T070000Z-au01.md", {"id": "steward-20261229T070000Z-au01", "kind": "question",
                                                        "topic": "propose auto: website:publish_post",
                                                        "written_at": iso(at(1)), "factory": "website"})
    p.md("requests/steward-20261229T070000Z-cl01.md", {"id": "steward-20261229T070000Z-cl01", "kind": "question",
                                                        "topic": "steward-cleanups-0a1b2c3d", "written_at": iso(at(1)),
                                                        "question": "1 branch older than 14 days with no open task",
                                                        "factory": "website"})


def test_sections_in_order_needs_you_first_and_front_matter(p):
    busy_week(p)
    out, fields, body = run(p.root)
    assert out["path"] == "reviews/2026-W53.md" and out["week"] == "2026-W53"
    heads = [x[3:] for x in body.splitlines() if x.startswith("## ")]
    assert heads == list(report.WEEK_PARTS)
    assert fields["from"] == "2026-12-28" and fields["to"] == "2027-01-03" and fields["role"] == "steward"
    assert fields["lines"] == out["lines"] == sum(len(part(body, n)) for n in report.WEEK_PARTS[1:])
    validate(fields)


def test_needs_you_holds_every_whenever_request_numbered_and_shown(p):
    busy_week(p)
    for i in range(30):  # never cut
        p.request(f"R-{100 + i}", f"later {i}", urgency="whenever", since=iso(at(6)))
    _, fields, body = run(p.root)
    lines = part(body, "Needs you")
    assert lines[:2] == ["- R-15 Pick a font (website): answer on its card",
                         "- R-9 Rename the blog section (website): reply with R-9"]
    assert len(lines) == 32 and fields["shown"] == ["R-15", "R-9"] + [f"R-{100 + i}" for i in range(30)]
    assert "R-16" not in body  # a today item belongs to the daily report


def test_goals_against_target_with_reason_and_fix(p):
    busy_week(p)
    p.targets("content", {"G2": "< 2 days"})
    p.status("content", goals=[{"goal": "G2", "value": 1, "target": 2, "measured_at": iso(at(4)), "source": "x"}])
    _, _, body = run(p.root)
    assert part(body, "Goals") == [
        "- website G1: 2 to 3 this week against >= 4, off track; reason: two posts slipped; "
        "fix: move one writer to posts",
        "- content G2: 1 this week against < 2 days, on track"]


def test_goal_with_no_reason_or_target(p):
    p.targets("website", {"G1": ">= 4", "G3": "steady"})
    run_record(p, "website", "web-lead-20261230T120000Z-ru02", iso(at(2)),
               goal_readings=[{"goal": "G1", "value": 1, "measured_at": iso(at(2)), "source": "x"},
                              {"goal": "G3", "value": 1, "measured_at": iso(at(2)), "source": "x"},
                              {"goal": "G1", "value": 9, "measured_at": iso(at(9)), "source": "x"}])  # next week
    _, _, body = run(p.root)
    assert part(body, "Goals") == [
        "- website G1: 1 this week against >= 4, off track; the lead recorded no reason or fix",
        "- website G3: 1 this week, on or off track unknown (target 'steady' can't be read)"]


def test_expired_and_parked(p):
    busy_week(p)
    p.event("withdrawn", written=iso(at(3)), short="Old ask", reason="no longer needed")
    p.event("withdrawn", written=iso(at(3)), short="Duplicate", reason="joins orchestrator-x")
    p.event("expired", written=iso(at(-3)), short="Last week's")
    _, _, body = run(p.root)
    assert part(body, "Expired and parked") == [
        "- Approve the old banner (website) expired",
        "- Old ask withdrawn: no longer needed",
        "- run web-lead-20261229T120000Z-ru01 (website) parked: waits on the owner's font choice"]


def test_rules_broken_and_findings_on_three_days(p):
    busy_week(p)
    p.event("rule", written=iso(at(4)), rule="AR-3", action="added")
    steward_report(p, "2026-12-29", [{"check": "commits", "what": "merge with no ledger event"}])
    steward_report(p, "2026-12-31", [{"check": "commits", "what": "merge with no ledger event"}])
    steward_report(p, "2027-01-05", [{"check": "commits", "what": "merge with no ledger event"}])  # next week
    _, _, body = run(p.root)
    assert part(body, "Rules that keep being broken") == ["- AR-2 suspended: a merge was undone"]
    assert part(body, "What keeps going wrong") == ["- steward records: intake file misses its source, on 3 days"]


def test_an_empty_week_is_one_line(p):
    out, fields, body = run(p.root)
    assert body.strip().splitlines()[-1] == report.EMPTY_WEEK
    assert fields["lines"] == 1 and fields["shown"] == [] and out["shown"] == []
    validate(fields)


def test_unreadable_sources_show_unknown(p):
    (p.root / "status").mkdir(exist_ok=True)
    (p.root / "status/waiting.json").write_text("{nope")
    (p.root / "steward").mkdir(exist_ok=True)
    (p.root / "steward/2026-12-29.md").write_bytes(b"---\nflags: [\xff\n---\n")
    _, fields, body = run(p.root)
    assert "what waits for you is unknown" in part(body, "Needs you")[0]
    assert part(body, "What keeps going wrong") == ["- steward/2026-12-29.md can't be read: its findings are unknown"]
    assert fields["shown"] == []


def test_rerun_week_option_and_time_zone(p):
    first, _, _ = run(p.root)
    second, _, _ = run(p.root)
    assert (first["path"], second["path"]) == ("reviews/2026-W53.md", "reviews/2026-W53-2.md")
    out, fields, _ = run(p.root, "--week", "2026-W52")
    assert out["path"] == "reviews/2026-W52.md" and (fields["from"], fields["to"]) == ("2026-12-21", "2026-12-27")
    (p.root / "nightshift.yaml").write_text("time_zone: Pacific/Kiritimati\nfactories: [website]\n")
    out, _, _ = run(p.root, now=datetime(2027, 1, 10, 11, 0, tzinfo=timezone.utc))  # already Monday 11 Jan there
    assert out["week"] == "2027-W01"


def test_deadline_check_reads_shown_in_reviews_too(p):
    p.request("R-9", "Rename the blog section", urgency="whenever")
    run(p.root)
    run(p.root)
    assert report.shown_in(p.root, "R-9") == ["reviews/2026-W53.md", "reviews/2026-W53-2.md"]
    assert report.was_shown(p.root, "R-9")
    assert report.shown_in(p.root, "R-9", day="2027-01-02") == ["reviews/2026-W53.md", "reviews/2026-W53-2.md"]
    assert report.shown_in(p.root, "R-9", day="2027-01-04") == []


def test_only_the_steward_and_bad_weeks(p, capsys):
    with pytest.raises(Refused):
        report.cli(["weekly"], ctx(p.root, role="web-lead"))
    for bad in ("2026-53", "2026-W00", "2026-W54", "2027-W53"):  # 2027 has 52 weeks
        with pytest.raises(UsageError):
            report.cli(["weekly", "--week", bad], ctx(p.root))
    assert not (p.root / "reviews").exists()
    base = ["--root", str(p.root), "--now", iso(NOW)]
    assert ns.main(base + ["--role", "web-lead", "report", "weekly"]) == 3
    assert ns.main(base + ["--role", "steward", "report", "weekly", "--week", "W1"]) == 2
    capsys.readouterr()
    assert ns.main(base + ["--role", "steward", "report", "weekly"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["path"] == "reviews/2026-W53.md" and out["command"] == "report weekly"
