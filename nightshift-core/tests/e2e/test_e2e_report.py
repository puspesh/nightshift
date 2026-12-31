"""S5 end to end: a day and a week of reports from the packaged skill (plan daily-report v1, checks 7 and 8).

From the unpacked zip, on a project set up with ``/factory init`` and ``/factory new development``
(test_scenario.py): the owner merges a PR with no approval behind it, the lead reports a blocked task,
one request waits for today and one for "whenever", and the plan approval lands in the ledger. The
steward runs its checks, then ``report daily`` twice and ``report weekly``. The report has its parts
in order within 15 lines, lists the today request in ``shown`` and leaves the whenever one to the
review; the deadline check finds each number in the file that showed it, the -2 rerun included.

Two reading checks follow (check 7): the new code and schemas name no vendor, and the secrets scan
passes on them.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from e2e_support import ADDRESS, BASE, CORE, Project, build_and_unpack, fake_gh, fm
from test_scenario import LEAD, init, new_factory, open_branch_pr

SKILL = CORE / "skill" / "nightshift-core"
DAILY_PARTS = ["Needs you", "Done since the last report", "In progress", "At risk or blocked", "Bottleneck", "Goals", "Next",
               "Health"]
WEEKLY_PARTS = ["Needs you", "Goals", "Expired and parked", "Rules that keep being broken"]


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


@pytest.fixture
def running(tmp_path, skill):
    p = Project(tmp_path, skill)
    init(p)
    new_factory(p)
    return p


def numbered(p: Project, short: str, urgency: str) -> tuple[str, str]:
    """A question from the lead, numbered for the owner: (request id, R-number)."""
    rid = p.request(LEAD, {"kind": "question", "short": short, "question": f"{short}?", "urgency": urgency,
                           "options": [{"option": "yes"}, {"option": "no"}], "recommendation": "yes"}, "dev")
    h = p.ok("orchestrator", "hash", str(p.root / "requests" / f"{rid}.md"))["hash"]
    return rid, p.ask_owner(rid, h)


def headings(body: str) -> list[str]:
    return [line[3:] for line in body.splitlines() if line.startswith("## ")]


def part(body: str, name: str, nested: bool = False) -> list[str]:
    head = f"## {name}\n"
    if head not in body:
        return []
    return [x for x in body.split(head, 1)[1].split("\n## ", 1)[0].splitlines()
            if x.startswith("- ") or (nested and x.startswith("  - "))]


def read(p: Project, rel: str) -> tuple[dict, str]:
    text = (p.root / rel).read_text()
    _, head, body = text.split("---\n", 2)
    fields = {}
    for line in head.splitlines():  # the report's own front matter, as written
        if ":" in line and not line.startswith(" "):
            k, _, v = line.partition(":")
            fields[k.strip()] = v.strip()
    return fields, body


def shown_in(p: Project, number: str) -> list[str]:
    """The deadline check, run from the unpacked skill the way the orchestrator's step reads it."""
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from nslib import report; "
            "print(json.dumps(report.shown_in(sys.argv[2], sys.argv[3])))")
    out = subprocess.run([sys.executable, "-I", "-c", code, str(p.skill / "scripts"), str(p.root), number],
                         cwd=p.cwd, env=p.env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def a_day(p: Project) -> dict:
    # The plan is approved: the owner merged its PR, and the orchestrator wrote the approval.
    plan_pr = open_branch_pr(p, LEAD, "plan/example-v1", "Plan: example v1", "Plan v1")
    plan_req = p.request(LEAD, {"kind": "todo", "short": "Merge plan PR", "for": "plan",
                                "what": f"Merge plan PR {plan_pr['number']}", "evidence": [f"pr:{plan_pr['number']}"],
                                "useful_until": "2027-01-06T10:00:00Z"}, "dev")
    plan_sha = p.gh_do(fake_gh.owner_merge, ADDRESS, plan_pr["number"])
    plan_hash = p.ok("orchestrator", "hash", str(p.body("# Work plan: example (v1)\n")))["hash"]
    p.ask_owner(plan_req, plan_hash)
    p.owner_approves(plan_req, "plan", plan_hash, source=f"pr:{plan_pr['number']}@{plan_sha}", factory="dev")

    # A merge on the base branch with no approval behind it.
    stray = open_branch_pr(p, "coder-1", "task/stray", "Stray change", "stray work")
    stray_sha = p.gh_do(fake_gh.owner_merge, ADDRESS, stray["number"])

    # The lead reports a blocked task and a ready one.
    today_rid, today = numbered(p, "Pick the launch day", "today")
    _, later = numbered(p, "Rename the docs folder", "whenever")
    p.ok(LEAD, "status", "write", "--factory", "dev", "--lead-number", "1", body=json.dumps({
        "state": "running", "reason": "one task blocked", "current_task": "example/v1/T1", "taken": [],
        "plans": [{"slug": "example", "version": 1, "status": "running"}], "last_runs": [],
        "goals": [{"goal": "G1", "value": 1, "target": 3, "measured_at": "2026-12-30T09:00:00Z", "source": "tasks"}],
        "pending_checks": [], "open_requests": [today_rid],
        "tasks": [{"id": "example/v1/T1", "stage": "build", "stage_since": "2026-12-30T09:00:00Z",
                   "blocked": True, "waits_on": [today]},
                  {"id": "example/v1/T2", "stage": "ready", "stage_since": "2026-12-30T09:30:00Z"}]}))
    p.ok("orchestrator", "status", "rebuild")
    # flow.json stands in for the stage-flow output (S2), which this package doesn't write yet.
    (p.root / "status" / "flow.json").write_text(json.dumps({
        "written_at": "2026-12-30T10:00:00Z", "bottleneck": "build",
        "stages": {"build": {"count": 2, "blocked": 1, "oldest_wait": 3600, "state": "amber"}}}))

    # The steward's daily run comes first, then the report.
    p.ok("steward", "steward", "run")
    return {"today": today, "today_rid": today_rid, "later": later, "stray_sha": stray_sha}


def test_a_day_and_a_week_of_reports(running):
    p = running
    day = a_day(p)

    out = p.ok("steward", "report", "daily")
    assert out["path"] == "reports/2026-12-30.md" and out["shown"] == [day["today"]]
    fields, body = read(p, out["path"])
    assert fields["role"] == "steward" and fields["date"] == '"2026-12-30"'
    heads = headings(body)
    assert heads == DAILY_PARTS, heads  # all eight, in order
    assert 1 <= out["lines"] <= 25 and out["lines"] == sum(len(part(body, n, nested=True)) for n in DAILY_PARTS[1:])

    needs = part(body, "Needs you")
    assert any(line.startswith(f"- {day['today']} Pick the launch day") for line in needs)
    assert day["later"] not in body.split("## Done")[0]  # whenever waits for the weekly review
    risk = part(body, "At risk or blocked")
    assert any(f"commit {day['stray_sha']}" in x and "no ledger event" in x for x in risk), risk
    assert f"- task T1 blocked: {day['today']}; owner {LEAD}" in risk
    assert any(x.startswith("  - Plan approved") for x in part(body, "Done since the last report", nested=True))
    assert part(body, "Bottleneck")[0].startswith("- build: 2 items, 1 blocked")
    assert "- Next to start in Example: task T2" in part(body, "Next")
    health = part(body, "Health")
    assert health[0].startswith("- Status age: dev ") and "with flags" in health[0]
    assert "1 wait for the weekly review" in health[-1]

    # A rerun the same day writes -2 and never touches the first; the deadline check reads both.
    again = p.ok("steward", "report", "daily")
    assert again["path"] == "reports/2026-12-30-2.md"
    assert (p.root / out["path"]).read_text().count("## ") == 8
    assert shown_in(p, day["today"]) == ["reports/2026-12-30.md", "reports/2026-12-30-2.md"]
    assert shown_in(p, day["later"]) == []

    # The week's review opens with the whenever request; then the deadline check finds it there.
    week = p.ok("steward", "report", "weekly", "--week", "2026-W53")
    assert week["path"] == "reviews/2026-W53.md" and week["shown"] == [day["later"]]
    wfields, wbody = read(p, week["path"])
    assert wfields["role"] == "steward" and wfields["from"] == '"2026-12-28"' and wfields["to"] == '"2027-01-03"'
    assert headings(wbody)[0] == "Needs you"
    assert [h for h in headings(wbody) if h in WEEKLY_PARTS] == headings(wbody)
    assert part(wbody, "Needs you") == [f"- {day['later']} Rename the docs folder (dev): reply with {day['later']}"]
    assert day["today"] not in part(wbody, "Needs you")[0]
    assert shown_in(p, day["later"]) == ["reviews/2026-W53.md"]

    # Only the steward writes either; the reports pass nothing on to a second writer.
    for args in (("report", "daily"), ("report", "weekly")):
        code, err = p.run(LEAD, *args)
        assert code == 3 and "only the steward" in err["error"]["message"], err
        code, err = p.run("orchestrator", *args)
        assert code == 3, err
    assert sorted(x.name for x in (p.root / "reports").iterdir()) == ["2026-12-30-2.md", "2026-12-30.md"]


def test_a_quiet_day_and_an_empty_week_are_one_line(running):
    p = running
    p.ok(LEAD, "status", "write", "--factory", "dev", "--lead-number", "1", body=json.dumps({
        "state": "idle", "reason": "nothing to do", "current_task": None, "taken": [], "plans": [],
        "last_runs": [], "goals": [], "pending_checks": [], "open_requests": [], "tasks": []}))
    # The code host can't search the base branch, which an earlier day's report showed once: while it
    # stays the same it is kept in the steward's report only, so the day stays quiet.
    (p.root / "steward").mkdir(exist_ok=True)
    (p.root / "steward" / "latest.json").write_text(json.dumps({"standing": [{
        "check": "proposals", "what": "can't search nightshift on its base branch nightshift-core", "factory": "dev",
        "evidence": "the code host's search_code didn't search nightshift-core, so no TODO line of nightshift was filed",
        "new": True}]}))
    p.ok("steward", "steward", "run")
    out = p.ok("steward", "report", "daily")
    _, body = read(p, out["path"])
    assert out["lines"] == 1 and out["shown"] == [], body
    assert body.strip().splitlines()[-1] == "Nothing needs you; all factories green"
    week = p.ok("steward", "report", "weekly", "--week", "2026-W53")
    _, wbody = read(p, week["path"])
    assert week["lines"] == 1, wbody
    assert wbody.strip().splitlines()[-1].startswith("Nothing waits for you")


# --------------------------------------------------------------------------
# Check 7: generic, and nothing secret-shaped

VENDORS = re.compile(r"github|vercel|beads|linear|openai|slack|notion|claude", re.I)
NEW_FILES = [
    SKILL / "scripts" / "nslib" / "report.py",
    CORE / "schemas" / "records" / "daily-report.json",
    CORE / "schemas" / "records" / "weekly-review.json",
]


@pytest.mark.parametrize("path", NEW_FILES, ids=lambda x: x.name)
def test_new_files_name_no_vendor(path):
    assert not VENDORS.search(path.read_text()), path


def test_report_rules_name_no_vendor():
    formats = (CORE / "docs" / "formats.md").read_text()
    sec = formats.split("## Daily report and weekly review", 1)[1].split("\n## ", 1)[0]
    cli = (CORE / "docs" / "cli.md").read_text()
    cli_sec = cli.split("### report (S5)", 1)[1].split("\n### ", 1)[0]
    assert not VENDORS.search(sec) and not VENDORS.search(cli_sec)


def test_secrets_scan_passes_on_the_s5_files(running):
    files = NEW_FILES + [CORE / "docs" / "formats.md", CORE / "docs" / "cli.md", Path(__file__)]
    assert running.ok("orchestrator", "secrets", "scan", *files)["findings"] == []
