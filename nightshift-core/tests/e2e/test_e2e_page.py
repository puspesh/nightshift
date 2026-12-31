"""S6 end to end: a day's records through `status rebuild` into the control page (plan control-page v1, checks 6, 7).

From the unpacked zip, on a project set up with ``/factory init`` and ``/factory new development``
(test_scenario.py): the lead asks the owner a question and asks to merge a PR, the orchestrator sends a
freeze on merges, the lead reports one task in progress and one blocked, a release is in
``status/releases.json`` and ``status/flow.json`` can't be read. The orchestrator runs ``status rebuild``.

page.json is then checked against the page's own sample day (control-page/samples/normal): it validates
like the sample, has the sample's shape (the same fields in every part), puts Needs you in the same order
(doable, then held by the freeze), and counts each icon from its own list. The page's state module from the
package, under a fixed clock, gives the same status line for both days once the sample has the same file
unreadable. The writer is the orchestrator, and nothing else may write it.

Two reading checks follow (check 6): the page, page.json's schema and code, and the page's rules name no
vendor, and the secrets scan passes on them.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from e2e_support import CORE, Project, build_and_unpack
from test_scenario import LEAD, init, new_factory

SAMPLE = CORE / "control-page" / "samples"
SAMPLE_DAY = "normal"
NODE = shutil.which("node")
REBUILD_AT = "2026-12-30T12:00:00Z"
VIEW_AT = "2026-12-30T12:05:00Z"  # the fixed clock the page is viewed at, five minutes after the rebuild
FREEZE_ENDS = "2026-12-30T16:00:00Z"
UNREADABLE = "status/flow.json"


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


@pytest.fixture
def running(tmp_path, skill):
    p = Project(tmp_path, skill)
    init(p)
    new_factory(p)
    return p


def hashed(p: Project, rel: str) -> str:
    return p.ok("orchestrator", "hash", str(p.root / rel))["hash"]


def a_day(p: Project) -> dict:
    # The lead asks the owner a question, numbered for the owner.
    q = p.request(LEAD, {"kind": "question", "short": "Pick the launch day", "question": "Which day?",
                         "urgency": "today", "options": [{"option": "Monday"}, {"option": "Friday"}],
                         "recommendation": "Monday"}, "dev")
    q_number = p.ask_owner(q, hashed(p, f"requests/{q}.md"))

    # And asks to merge a reviewed PR; a freeze on merges then holds it.
    content = "a" * 64
    m = p.request(LEAD, {"kind": "approval", "short": "Merge PR 7", "for": "merge", "what": "Merge PR 7 at 1234abc",
                         "hash": content, "effect_type": "merge_code_pr", "evidence": ["pr:7"],
                         "undo": "a revert PR", "expires_at": "2027-01-06T10:00:00Z"}, "dev")
    m_number = p.ask_owner(m, content)
    freeze = p.ok("orchestrator", "announce", "send", "--audience", "factory:dev", "--urgency", "normal",
                  "--text", "No merges into the base branch until the check is done.",
                  "--why", "A made-up check is running.", "--expires", FREEZE_ENDS, "--holds", "merge_code_pr")["id"]

    # The lead reports one task in progress and one blocked on the owner's answer.
    p.ok(LEAD, "status", "write", "--factory", "dev", "--lead-number", "1", body=json.dumps({
        "state": "running", "reason": "one task blocked", "current_task": "example/v1/T1", "taken": [],
        "plans": [{"slug": "example", "version": 1, "status": "running"}], "last_runs": [],
        "goals": [{"goal": "G1", "value": 1, "target": 3, "measured_at": "2026-12-30T09:00:00Z", "source": "tasks"}],
        "pending_checks": [], "open_requests": [q, m],
        "tasks": [{"id": "example/v1/T1", "stage": "build", "stage_since": "2026-12-30T09:00:00Z"},
                  {"id": "example/v1/T2", "stage": "build", "stage_since": "2026-12-30T09:30:00Z",
                   "blocked": True, "waits_on": [q_number]}]}))

    # releases.json and flow.json stand in for the S2 generators, which the rebuild below leaves out
    # (--only): one release, and a flow file cut off mid-write, so it can't be read.
    release = json.loads((SAMPLE / SAMPLE_DAY / "nightshift" / "status" / "releases.json").read_text())["releases"][0]
    release = {**release, "number": "P-1", "factory": "dev", "short": "Signup copy", "title": "Signup copy",
               "done_at": "2026-12-30T11:00:00Z"}
    (p.root / "status" / "releases.json").write_text(json.dumps(
        {"skill": "0.1.0", "written_at": "2026-12-30T11:30:00Z", "releases": [release]}))
    (p.root / UNREADABLE).write_text('{"skill": "0.1.0", "written_at": "2026-12-3')

    p.clock = 2 * 3600 - 1  # the rebuild runs at REBUILD_AT (each run ticks the clock once)
    p.ok("orchestrator", "status", "rebuild", "--only", "waiting,agents,schedules,tools,page")
    return {"question": q_number, "merge": m_number, "freeze": freeze}


# --------------------------------------------------------------------------
# Comparing with the sample day


def sample_page() -> dict:
    return json.loads((SAMPLE / SAMPLE_DAY / "nightshift" / "status" / "page.json").read_text())


def shape(page: dict) -> dict:
    """The page's field names in each part, without the values."""
    blocks = {b["kind"]: b for b in page["blocks"]}
    fac = blocks["factory"]
    items = [i for i in page["needs_you"] if i["group"] != "doc_edits"]
    return {"page": sorted(page), "factory block": sorted(fac), "icons": sorted(fac["icons"]),
            "goal": sorted(fac["goal"] or {}), "orchestrator block": sorted(blocks["orchestrator"]),
            "needs item": sorted(items[0]), "health inputs": sorted(page["health_inputs"]),
            "status file": sorted(page["health_inputs"]["status_files"][0]),
            "freeze": sorted(page["freeze"][0]), "latest": sorted(page["latest"][0])}


def validator():
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(x.read_text()) for x in (CORE / "schemas" / "records").glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    return jsonschema.Draft202012Validator(json.loads((CORE / "schemas" / "records" / "page.json").read_text()),
                                           registry=registry)


def status_line(state_js: Path, page: dict, now: str) -> dict:
    """The page's state module, as the page loads it, under a fixed clock."""
    if not NODE:
        pytest.skip("no JavaScript runtime (node) installed")
    code = ("const fs=require('fs'),vm=require('vm');const box={module:{exports:{}}};box.self=box;"
            "vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),box);const S=box.module.exports;"
            "const a=JSON.parse(fs.readFileSync(0,'utf8'));const s=S.statusLine(a.page,a.now,{});"
            "console.log(JSON.stringify({headline:s.headline,kind:s.kind,problems:s.problems,"
            "freezes:s.freezes.map(f=>f.holds),health:S.healthProblems(a.page,a.now,{}).map(x=>x.kind||x.text)}))")
    out = subprocess.run([NODE, "-e", code, str(state_js)], input=json.dumps({"page": page, "now": Date(now)}),
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def Date(iso: str) -> int:  # noqa: N802 - the page's clock is milliseconds, like JavaScript's Date
    from datetime import datetime
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def with_unreadable(page: dict, rel: str) -> dict:
    page = copy.deepcopy(page)
    for f in page["health_inputs"]["status_files"]:
        if f["path"] == rel:
            f.update(readable=False, written_at=None)
            return page
    page["health_inputs"]["status_files"].append({"path": rel, "readable": False, "written_at": None})
    return page


# --------------------------------------------------------------------------
# The day


def test_a_day_through_status_rebuild_matches_the_sample_day(running):
    p = running
    day = a_day(p)
    page = p.json("status/page.json")
    sample = sample_page()

    # Written by the orchestrator, valid like the sample, with the sample's fields in every part.
    assert page["role"] == "orchestrator" and page["written_at"] == REBUILD_AT
    v = validator()
    v.validate(page)
    v.validate(sample)
    assert shape(page) == shape(sample)
    (fac,) = [b for b in page["blocks"] if b["kind"] == "factory"]

    # Needs you: the question is doable, the merge is held by the freeze, in the sample's order.
    needs = [(i["group"], i["number"], i["icon"], i["command"]) for i in page["needs_you"]]
    assert needs == [("doable", day["question"], "question", f"show {day['question']}"),
                     ("held", day["merge"], "approve", f"show {day['merge']}")]
    order = ["incident", "doable", "held", "doc_edits"]
    assert [i["group"] for i in sample["needs_you"]] == sorted((i["group"] for i in sample["needs_you"]), key=order.index)
    assert page["freeze"] == [{"announcement": day["freeze"], "audience": "factory:dev", "holds": ["merge_code_pr"],
                               "ends_at": FREEZE_ENDS,
                               "source": f"announcements/{day['freeze']}/announcement.md"}]

    # The factory's block: each icon's count is its list's count.
    icons = fac["icons"]
    assert fac["name"] == "dev" and fac["readable"] and fac["state"] == "running"
    assert icons["needs_you"]["count"] == len(icons["needs_you"]["items"]) == 2
    # blocked is a flag on a task, not a stage: both tasks are in progress, one of them blocked.
    assert icons["in_progress"]["count"] == len(icons["in_progress"]["items"]) == 2
    assert icons["blocked"]["count"] == len(icons["blocked"]["items"]) == 1
    assert icons["blocked"]["items"] == ["example/v1/T2"]
    assert icons["release"]["number"] == "P-1" and icons["release"]["source"] == "status/releases.json"
    assert icons["incident"]["key"] is None
    assert [x["number"] for x in page["latest"] if x.get("number")] == ["P-1"]

    # The flow file that can't be read is listed as unreadable, never as ok.
    files = {f["path"]: f for f in page["health_inputs"]["status_files"]}
    assert files[UNREADABLE] == {"path": UNREADABLE, "readable": False, "written_at": None}
    assert files["status/waiting.json"]["readable"] and files["factories/dev/status.json"]["readable"]

    # The state module from the package, under a fixed clock, gives the sample's status line once the
    # sample has the same file unreadable: running, one problem (the unreadable file), merges paused.
    state_js = p.skill / "control-page" / "state.js"
    ours = status_line(state_js, page, VIEW_AT)
    now = json.loads((SAMPLE / "days.json").read_text())["now"]
    theirs = status_line(state_js, with_unreadable(sample, UNREADABLE), now)
    assert ours == theirs, (ours, theirs)
    assert ours["headline"] == "Running \u00b7 1 problem" and ours["freezes"] == [["merge_code_pr"]]
    assert status_line(state_js, sample, now)["problems"] == 0  # the sample day itself has none

    # Only the orchestrator rebuilds status; nothing else writes page.json.
    before = (p.root / "status" / "page.json").read_bytes()
    for role in (LEAD, "steward", "coder-1"):
        code, err = p.run(role, "status", "rebuild")
        assert code == 3, err
    assert (p.root / "status" / "page.json").read_bytes() == before


# --------------------------------------------------------------------------
# Check 6: generic, and nothing secret-shaped

# The page's own list (tests/control_page): "claude" is left out because the page reads files through the
# platform's files feature (window.claude.use), and "linear" because CSS has linear-gradient.
VENDORS = re.compile(r"github|vercel|beads|openai|slack|google|notion", re.I)
PAGE_FILES = ["index.html", "app.js", "state.js", "style.css"]


def page_rules() -> str:
    formats = (CORE / "docs" / "formats.md").read_text().split("## Control page data", 1)[1].split("\n## ", 1)[0]
    role = (CORE / "skill" / "nightshift-core" / "roles" / "orchestrator.md").read_text()
    role = role.split("### The control page", 1)[1].split("\n### ", 1)[0]
    return formats + role


def test_the_page_its_data_and_its_rules_name_no_vendor(skill):
    texts = {name: (skill / "control-page" / name).read_text() for name in PAGE_FILES}
    texts["page.json schema"] = (CORE / "schemas" / "records" / "page.json").read_text()
    texts["page.py"] = (CORE / "skill" / "nightshift-core" / "scripts" / "nslib" / "page.py").read_text()
    texts["rules"] = page_rules()
    found = {name: VENDORS.findall(text) for name, text in texts.items() if VENDORS.search(text)}
    assert not found, found


def test_secrets_scan_passes_on_the_page(running, skill):
    files = [skill / "control-page", CORE / "schemas" / "records" / "page.json",
             CORE / "skill" / "nightshift-core" / "scripts" / "nslib" / "page.py", Path(__file__)]
    assert running.ok("orchestrator", "secrets", "scan", *files)["findings"] == []
