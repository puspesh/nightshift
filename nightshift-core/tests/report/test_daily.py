"""daily-report T2: ``report daily`` (acceptance checks 2, 3 and 4), with a fixed clock."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import ns
from nslib import Refused, records, report

NOW = datetime(2026, 12, 30, 9, 0, tzinfo=timezone.utc)
SCHEMAS = Path(__file__).resolve().parents[2] / "schemas" / "records"


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(**kw):
    return iso(NOW - timedelta(**kw))


class Project:
    def __init__(self, root, factories=("website", "content")):
        self.root, self.n = root, 0
        (root / "nightshift.yaml").write_text(
            f"time_zone: UTC\nsteward: '07:00'\ndaily_report: '09:00'\nfactories: [{', '.join(factories)}]\n")
        self.json("status/agents.json", {"agents": [
            {"role": "steward", "kind": "steward", "factory": None},
            {"role": "web-lead", "kind": "lead", "factory": "website"},
            {"role": "content-lead", "kind": "lead", "factory": "content"}]})
        for f in factories:
            self.targets(f, {})
        self.status("website")
        self.status("content")
        self.steward()

    def targets(self, factory, goals):
        """The factory's goal definitions: id -> target, as in factory.yaml."""
        (self.root / f"factories/{factory}/type").mkdir(parents=True, exist_ok=True)
        (self.root / f"factories/{factory}/type/type.yaml").write_text("type: sometype\n")
        rows = "".join(f"  - id: {g}\n    target: '{t}'\n" for g, t in goals.items())
        (self.root / f"factories/{factory}/factory.yaml").write_text(
            f"factory: {factory}\n" + (f"goals:\n{rows}" if rows else ""))

    def json(self, rel, data):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data))

    def md(self, rel, fields, body=""):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(records.join_front_matter(fields, body))

    def rid(self, role="orchestrator"):
        self.n += 1
        return f"{role}-20261230T0{self.n:05d}Z-ab{self.n:02d}"

    def status(self, factory, written=None, **fields):
        self.json(f"factories/{factory}/status.json",
                  {"written_at": written or ago(minutes=30), "factory": factory, "state": "running", **fields})

    def steward(self, run_at=None, flags=(), checks=()):
        self.json("steward/latest.json", {"id": "steward-20261230T070000Z-st01", "run_at": run_at or ago(hours=2),
                                           "checks": list(checks), "flags": list(flags)})

    def request(self, number, short, urgency="today", kind="question", factory="website", **item):
        rid = self.rid("web-lead")
        self.md(f"requests/{rid}.md", {"id": rid, "kind": kind, "short": short, "urgency": urgency,
                                       "factory": factory})
        w = self.waiting()
        w["items"].append({"number": number, "request": rid, "kind": kind, "factory": factory, "short": short,
                           "since": item.pop("since", ago(hours=3)), "unblocks": item.pop("unblocks", []), **item})
        self.json("status/waiting.json", w)
        return rid

    def waiting(self):
        p = self.root / "status/waiting.json"
        return json.loads(p.read_text()) if p.is_file() else {"items": [], "queued": []}

    def event(self, kind, written=None, **fields):
        rid = self.rid()
        self.md(f"ledger/2026-12/{rid}.md", {"written_at": written or ago(hours=1), "id": rid, "kind": kind, **fields})


@pytest.fixture
def p(ns_root):
    return Project(ns_root)


def ctx(root, role="steward", now=NOW):
    return records.make_ctx(root, role=role, now=now, command="report daily")


def run(root, *argv, now=NOW):
    out = report.cli(["daily", *argv], ctx(root, now=now))
    fields, body = records.read(root / out["path"])
    return out, fields, body


def part(body, name):
    head = f"## {name}\n"
    if head not in body:
        return []
    return [x for x in body.split(head, 1)[1].split("\n## ", 1)[0].splitlines() if x.startswith(("- ", "  - "))]


def validate(fields):
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(f.read_text()) for f in SCHEMAS.glob("*.json")]
    reg = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / "daily-report.json").read_text())
    jsonschema.Draft202012Validator(s, registry=reg).validate(fields)


def busy_day(p):
    p.targets("website", {"G1": ">= 4"})
    p.request("R-12", "Approve the pricing copy", kind="approval", card="card-1", unblocks=["web/v1/T2"])
    p.event("done", short="Pricing page published", factory="website")
    p.status("website", tasks=[{"id": "web/v1/T3", "stage": "build", "stage_since": ago(hours=5), "blocked": True,
                                "waits_on": ["R-12"]}],
             goals=[{"goal": "G1", "value": 2, "target": 4, "pace_needed": 3, "measured_at": ago(hours=1),
                     "source": "task store"}])
    p.json("status/flow.json", {"written_at": ago(minutes=5), "bottleneck": "build",
                                "stages": {"build": {"count": 3, "blocked": 1, "oldest_wait": 7200, "state": "red"}}})
    p.json("status/schedules.json", {"schedules": [{"role": "web-lead", "factory": "website", "when": "10:00",
                                                    "on": True}]})


def test_seven_parts_in_order_with_front_matter(p):
    busy_day(p)
    out, fields, body = run(p.root)
    assert out["path"] == "reports/2026-12-30.md"
    heads = [line[3:] for line in body.splitlines() if line.startswith("## ")]
    assert heads == list(report.PARTS)
    for key in ("date", "written_at", "since", "shown", "status_ages", "steward_run", "lines"):
        assert key in fields, key
    assert fields["date"] == "2026-12-30" and fields["role"] == "steward"
    assert fields["since"] == ago(hours=24)  # no earlier report
    assert fields["shown"] == ["R-12"] and out["shown"] == ["R-12"]
    assert fields["lines"] == out["lines"] == sum(len(part(body, n)) for n in report.PARTS[1:])
    validate(fields)


def test_needs_you_from_waiting_and_requests(p):
    p.request("R-3", "Old question", since=ago(hours=9))
    p.request("R-4", "Unblocks two", unblocks=["a/v1/T1", "a/v1/T2"])
    p.request("R-5", "Incident fix", blocks_incident=True, card="card-5")
    p.request("R-6", "Held one", held_by_freeze=True)
    p.request("L-2", "Doc edit to principles", kind="lesson")
    p.md("lessons/2026-12/steward-20261230T050000Z-de02.md", {
        "id": "steward-20261230T050000Z-de02", "number": "L-2", "factory": None, "doc": "principles.md",
        "doc_kind": "principles", "place": "[P-3]", "action": "reword", "old": "Old.", "new": "New.",
        "why": "Seen twice", "origins": ["web-lead-20261229T010000Z-ls01"], "state": "open", "first_shown": None,
        "written_at": ago(hours=4), "role": "steward"})
    p.request("R-7", "Some time", urgency="whenever")
    p.request("R-8", "Site moved", kind="fyi")
    _, fields, body = run(p.root)
    lines = part(body, "Needs you")
    # A lesson item (an L-number) is shown once, under Doc edits, not under Needs you (learning T4).
    assert [x.split()[1] for x in lines] == ["R-5", "R-4", "R-3", "R-6"]
    assert [x.split()[1] for x in part(body, "Doc edits") if x.startswith("- ")] == ["L-2"]
    assert lines[0].endswith("Answer on its card.") and lines[1].endswith("Reply with R-4.")
    assert "(after the freeze)" in lines[-1]
    assert fields["shown"] == ["R-5", "R-4", "R-3", "R-6", "L-2"]
    also = part(body, "Health")[-1]
    assert "notices: Site moved" in also and "1 wait for the weekly review" in also


def test_done_since_the_last_report_from_the_ledger_and_tasks(p):
    p.event("done", short="Post published", factory="content")
    p.event("done-by-owner", short="Domain signed in", factory="website")
    p.event("approval", **{"for": "plan", "short": "pricing/v2", "factory": "website"})
    p.event("approval", **{"for": "effect", "short": "not a plan"})
    p.event("done", written=ago(hours=30), short="Too old")
    p.status("content", tasks=[{"id": "post/v1/T1", "stage": "done", "stage_since": ago(hours=2)},
                               {"id": "post/v1/T0", "stage": "done", "stage_since": ago(hours=40)}])
    _, _, body = run(p.root)
    lines = part(body, report.DONE)
    assert "  - Post published (content)" in lines
    assert "  - Domain signed in, done by you (website)" in lines
    assert "  - Plan approved: pricing/v2 (website)" in lines
    assert "  - task T1, task closed (content)" in lines
    assert lines.count("- Other changes: 3 done") == 1 and "- Post: 1 done" in lines
    assert len(lines) == 6


def test_at_risk_has_blocked_red_and_unapproved_merges_with_owner(p):
    p.status("website", state="incident", reason="site down",
             tasks=[{"id": "web/v1/T3", "stage": "build", "stage_since": ago(hours=5), "blocked": True,
                     "waits_on": ["R-12"]}])
    p.json("status/flow.json", {"bottleneck": "review", "factories": {"content": {"stages": {
        "review": {"count": 4, "oldest_wait": 18000, "state": "red"}}}}})
    p.steward(flags=[{"check": "commits", "what": "merge on site@main with no ledger event",
                      "factory": "website", "evidence": "commit abc1234"},
                     {"check": "records", "what": "a broken record"}])
    _, _, body = run(p.root)
    lines = part(body, report.RISK)
    assert "- merge on site@main with no ledger event (commit abc1234); owner web-lead" in lines
    assert "- website incident: site down; owner web-lead" in lines
    assert "- task T3 blocked: R-12; owner web-lead" in lines
    assert "- content review is red: 4 items, oldest waiting 5h; owner content-lead" in lines
    assert not any("broken record" in x for x in lines)
    assert "Also" not in "".join(x for x in part(body, "Health") if "merge" in x)


def test_bottleneck_from_flow_and_what_clears_it(p):
    p.json("status/flow.json", {"bottleneck": "waiting_on_owner", "stages": {
        "waiting_on_owner": {"count": 2, "oldest_wait": 3600, "state": "amber"}}})
    _, _, body = run(p.root)
    assert part(body, report.BOTTLENECK) == [
        "- waiting_on_owner: 2 items, oldest waiting 1h; to clear it, answer the items under Needs you"]
    (p.root / "status/flow.json").write_text("{not json")
    _, _, body = run(p.root)
    assert part(body, report.BOTTLENECK) == ["- unknown: status/flow.json can't be read"]


def test_goals_one_line_each_off_track_first(p):
    p.status("website", goals=[{"goal": "G1", "value": 5, "target": 4, "measured_at": ago(hours=1), "source": "x"}])
    p.status("content", goals=[{"goal": "G2", "value": 1, "target": 4, "pace_needed": 2,
                                "measured_at": ago(hours=1), "source": "x"}])
    p.targets("website", {"G1": ">= 4 posts"})
    p.targets("content", {"G2": ">= 4"})
    _, _, body = run(p.root)
    assert part(body, report.GOALS) == ["- content G2: 1 against >= 4, off track (needs >= 2 by now)",
                                        "- website G1: 5 against >= 4 posts, on track"]


def test_lower_is_better_goals_and_unreadable_targets(p):
    p.targets("website", {"G1": "< 1 day", "G2": "< 1 day", "G3": "about right"})
    p.status("website", goals=[{"goal": g, "value": v, "target": 1, "measured_at": ago(hours=1), "source": "x"}
                               for g, v in (("G1", 0.5), ("G2", 3), ("G3", 2))]
             + [{"goal": "G4", "value": 1, "target": 1, "measured_at": ago(hours=1), "source": "x"},
                {"goal": "G1", "value": "fast", "target": 1, "measured_at": ago(hours=1), "source": "x"}])
    _, _, body = run(p.root)
    lines = part(body, report.GOALS)
    assert lines[0] == "- website G2: 3 against < 1 day, off track"
    assert lines[-1] == "- website G1: 0.5 against < 1 day, on track"
    unknown = lines[1:-1]
    assert "- website G3: 2, on or off track unknown (target 'about right' can't be read)" in unknown
    assert "- website G4: 1, on or off track unknown (no target in its definition)" in unknown
    assert "- website G1: fast, on or off track unknown (the reading isn't a number)" in unknown


def test_next_has_schedules_and_ready_tasks(p):
    p.json("status/schedules.json", {"schedules": [
        {"role": "web-lead", "factory": "website", "when": "13:00", "on": True},
        {"role": "steward", "factory": None, "when": "07:00", "on": True},
        {"role": "content-lead", "factory": "content", "when": "08:00", "on": False}]})
    p.status("content", tasks=[{"id": "post/v1/T2", "stage": "ready", "stage_since": ago(hours=1)}])
    p.event("done", short="Post published")  # what runs next alone is a day with nothing to report
    _, _, body = run(p.root)
    assert part(body, report.NEXT) == ["- Every day at 7:00 AM, the steward checks the records",
                                       "- Every day at 1:00 PM, the web lead checks in (website)",
                                       "- Next to start in Post (content): task T2"]


def test_health_line_ages_steward_and_also(p):
    (p.root / "factories/content/status.json").write_text("{broken")
    p.status("website", written=ago(hours=3), state="paused")
    p.md("factories/website/intake/orchestrator-20261230T080000Z-in01.md",
         {"id": "orchestrator-20261230T080000Z-in01", "written_at": ago(hours=1)})
    p.md("factories/website/runs/2026-12/web-lead-20261230T060000Z-ru01.md",
         {"id": "web-lead-20261230T060000Z-ru01", "written_at": ago(hours=3), "result": "parked",
          "trigger": {"kind": "schedule", "at": ago(hours=3)}})
    w = p.waiting()
    w["queued"] = [{"request": "x", "factory": "website", "cap": "asks_per_day"}]
    p.json("status/waiting.json", w)
    out, fields, body = run(p.root)
    health = part(body, "Health")
    assert health[0].startswith("- Status age: website 3h, content unknown. Steward: last run at 07:00")
    assert health[1] == ("- Also: 1 queued past a cap; 1 filed for paused website; "
                         "1 scheduled runs skipped at approvals_waiting_max")
    assert fields["status_ages"] == {"website": 10800, "content": "unknown"}
    validate(fields)


def test_a_failed_steward_run_is_named(p):
    p.steward(run_at=ago(days=1))  # yesterday's: today's 07:00 run is missing
    out, fields, body = run(p.root)
    assert fields["steward_run"]["result"] == "failed"
    assert "Steward: last run FAILED" in part(body, "Health")[0]
    p.steward(checks=[{"check": "commits", "result": "error"}])
    _, fields, _ = run(p.root)
    assert fields["steward_run"]["result"] == "failed"


def test_fifteen_lines_outside_needs_you_cut_and_counted(p):  # now 25 lines (core-follow-ups-5, D2)
    for i in range(20):
        p.request(f"R-{i + 1}", f"question {i + 1}")
    for i in range(22):
        p.event("done", short=f"effect {i}", factory="website")
    p.targets("website", {f"G{i}": ">= 4" for i in (0, 1, 2, 9)})
    p.status("website", goals=[{"goal": f"G{i}", "value": 9, "target": 4, "measured_at": ago(hours=1),
                                "source": "x"} for i in range(3)]
             + [{"goal": "G9", "value": 0, "target": 4, "measured_at": ago(hours=1), "source": "x"}])
    p.json("status/schedules.json", {"schedules": [{"role": "web-lead", "when": f"1{i}:00", "on": True}
                                                   for i in range(3)]})
    out, fields, body = run(p.root)
    assert fields["lines"] <= 25 and fields["lines"] == sum(len(part(body, n)) for n in report.PARTS[1:])
    assert len(part(body, "Needs you")) == 20 and len(fields["shown"]) == 20  # never cut
    assert part(body, report.GOALS) == ["- website G9: 0 against >= 4, off track", "- and 3 on track"]
    done = part(body, report.DONE)  # a plan heading, its lines, then the count
    assert done[-1] == f"- and {22 - (len(done) - 2)} more in the control page"
    assert out["cut"][report.GOALS] == 3 and out["cut"][report.DONE] == 22 - (len(done) - 2)
    assert part(body, report.NEXT) == [f"- Every day at {t}, the web lead checks in"
                                       for t in ("10:00 AM", "11:00 AM", "12:00 PM")]
    validate(fields)


def test_never_over_fifteen_even_when_everything_is_long(p):  # now 25 lines (core-follow-ups-5, D2)
    for i in range(30):
        p.event("done", short=f"effect {i}")
    p.status("website", tasks=[{"id": f"w/v1/T{i}", "stage": "ready", "stage_since": ago(hours=1)} for i in range(30)]
             + [{"id": f"w/v1/B{i}", "stage": "build", "stage_since": ago(hours=1), "blocked": True}
                for i in range(30)])
    out, fields, body = run(p.root)
    assert fields["lines"] == 25
    assert part(body, report.RISK)[-1].startswith("- and ") and part(body, report.NEXT)[-1].endswith("and 27 more")


def test_a_day_with_nothing_is_one_line(p):
    out, fields, body = run(p.root)
    assert body.strip().splitlines()[-1] == report.EMPTY_DAY
    assert fields["lines"] == 1 and fields["shown"] == [] and out["lines"] == 1
    validate(fields)


def test_unreadable_waiting_is_unknown_and_the_report_still_comes(p):
    (p.root / "status").mkdir(exist_ok=True)
    (p.root / "status/waiting.json").write_text("[oops")
    out, fields, body = run(p.root)
    assert "what needs you is unknown" in part(body, "Needs you")[0]
    assert fields["shown"] == []


def test_rerun_writes_dash_2_and_since_is_the_last_report(p):
    first, f1, _ = run(p.root)
    later = NOW + timedelta(hours=2)
    p.request("R-40", "Late question")
    second, f2, _ = run(p.root, now=later)
    assert first["path"] == "reports/2026-12-30.md" and second["path"] == "reports/2026-12-30-2.md"
    assert f2["since"] == f1["written_at"]
    third, _, _ = run(p.root, now=later + timedelta(minutes=1))
    assert third["path"] == "reports/2026-12-30-3.md"
    assert (p.root / first["path"]).read_text().count("R-40") == 0  # never overwritten


def test_deadline_check_reads_shown_in_every_report_of_the_day(p):
    run(p.root)
    p.request("R-41", "Asked after the first report")
    run(p.root, now=NOW + timedelta(hours=3))
    assert report.shown_in(p.root, "R-41") == ["reports/2026-12-30-2.md"]
    assert report.was_shown(p.root, "R-41") and not report.was_shown(p.root, "R-99")
    assert report.shown_in(p.root, "R-41", day="2026-12-29") == []


def test_date_option_and_time_zone(p):
    (p.root / "nightshift.yaml").write_text("time_zone: Asia/Singapore\nsteward: '07:00'\nfactories: [website]\n")
    out, fields, _ = run(p.root, now=datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc))
    assert out["path"] == "reports/2026-12-31.md" and fields["date"] == "2026-12-31"
    out, _, _ = run(p.root, "--date", "2026-12-29")
    assert out["path"] == "reports/2026-12-29.md"


def test_only_the_steward_writes_it(p):
    with pytest.raises(Refused):
        report.cli(["daily"], ctx(p.root, role="web-lead"))
    assert not (p.root / "reports").exists()


def test_cli_exit_codes(p, capsys):
    base = ["--root", str(p.root), "--now", iso(NOW)]
    assert ns.main(base + ["--role", "web-lead", "report", "daily"]) == 3
    assert ns.main(base + ["--role", "steward", "report", "daily", "--date", "30-12-2026"]) == 2
    assert ns.main(base + ["--role", "steward", "report", "weekly", "--week", "2026-W60"]) == 2
    capsys.readouterr()
    assert ns.main(base + ["--role", "steward", "report", "daily"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] and out["path"] == "reports/2026-12-30.md" and out["command"] == "report daily"


def test_next_alone_is_still_a_quiet_day(p):
    p.json("status/schedules.json", {"schedules": [{"role": "steward", "when": "07:00", "on": True}]})
    _, fields, body = run(p.root)
    assert report.EMPTY_DAY in body and fields["lines"] == 1


def test_a_bad_number_in_a_status_or_flow_file_does_not_stop_the_report(p):
    p.json("status/flow.json", {"bottleneck": "build", "stages": {"build": {"count": "many", "oldest_wait": "long",
                                                                             "blocked": None, "state": "red"}},
                                "factories": {"website": {"stages": {"build": {"count": 2, "oldest_wait": "x",
                                                                               "state": "red"}}}}})
    _, _, body = run(p.root)
    assert part(body, report.BOTTLENECK)[0].startswith("- build: 0 items; to clear it")
    assert "- website build is red: 2 items; owner web-lead" in part(body, report.RISK)
