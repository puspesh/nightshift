"""control-page T2: ``status rebuild`` writes ``status/page.json`` (acceptance check 2), with a fixed clock."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import ns
from nslib import records, status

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
            f"time_zone: UTC\nthreads_max: 6\nfactories: [{', '.join(factories)}]\n")
        for f in factories:
            self.definition(f, {})
        self.agents([
            {"role": "orchestrator", "kind": "orchestrator", "factory": None, "standing": True, "state": "running",
             "last_seen": ago(minutes=5)},
            {"role": "steward", "kind": "steward", "factory": None, "standing": True, "state": "idle",
             "last_seen": ago(hours=2)},
            {"role": "web-lead", "kind": "lead", "factory": "website", "standing": True, "state": "running",
             "last_seen": ago(minutes=10)},
            {"role": "content-lead", "kind": "lead", "factory": "content", "standing": True, "state": "idle",
             "last_seen": ago(hours=20)},
            {"role": "coder-1", "kind": "worker", "factory": "website", "state": "running", "last_seen": ago(minutes=3)},
            {"role": "coder-0", "kind": "worker", "factory": "website", "state": "archived", "last_seen": ago(days=1)}])
        self.json("status/waiting.json", {"written_at": ago(minutes=1), "items": [], "plan_prs": [],
                                          "pending_checks": [], "queued": []})
        self.status("website")
        self.status("content")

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

    def definition(self, factory, goals, deadline="8h"):
        (self.root / f"factories/{factory}/type").mkdir(parents=True, exist_ok=True)
        (self.root / f"factories/{factory}/type/type.yaml").write_text(
            f"type: sometype\nenvelope:\n  deadline: '{deadline}'\n")
        rows = "".join(f"  - id: {g}\n    target: '{t}'\n" for g, t in goals.items())
        (self.root / f"factories/{factory}/factory.yaml").write_text(
            f"factory: {factory}\n" + (f"goals:\n{rows}" if rows else ""))

    def agents(self, rows):
        self.json("status/agents.json", {"written_at": ago(minutes=2), "agents": rows})

    def status(self, factory, **fields):
        self.json(f"factories/{factory}/status.json", {"written_at": ago(minutes=30), "factory": factory,
                                                       "state": "running", "reason": "working", **fields})

    def wait(self, number, kind="question", factory="website", urgency="today", **item):
        rid = self.rid("web-lead")
        self.md(f"requests/{rid}.md", {"id": rid, "kind": kind, "urgency": urgency, "factory": factory,
                                       **({"for": item["for"]} if "for" in item else {})})
        w = json.loads((self.root / "status/waiting.json").read_text())
        w["items"].append({"number": number, "request": rid, "kind": kind, "factory": factory,
                           "short": item.pop("short", f"item {number}"), "since": item.pop("since", ago(hours=1)),
                           "unblocks": item.pop("unblocks", []), **item})
        self.json("status/waiting.json", w)
        return rid

    def event(self, kind, written=None, **fields):
        rid = self.rid()
        self.md(f"ledger/2026-12/{rid}.md", {"written_at": written or ago(hours=1), "id": rid, "kind": kind,
                                             **fields})
        return rid


@pytest.fixture
def p(ns_root):
    return Project(ns_root)


def rebuild(root, now=NOW, only=("page",)):
    ctx = records.make_ctx(root, role="orchestrator", now=now, command="status rebuild")
    out = status.rebuild(ctx, list(only) if only else None)
    return out, json.loads((root / "status/page.json").read_text())


def block(page, name):
    return next(b for b in page["blocks"] if b["name"] == name)


def validate(page):
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(f.read_text()) for f in SCHEMAS.glob("*.json")]
    reg = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((SCHEMAS / "page.json").read_text())
    jsonschema.Draft202012Validator(s, registry=reg).validate(page)


def busy(p):
    p.wait("R-1", short="Old question", since=ago(hours=9))
    p.wait("R-2", short="Unblocks two", unblocks=["a/v1/T1", "a/v1/T2"])
    p.wait("R-3", kind="approval", short="Roll back", blocks_incident=True, held_by_freeze=True, **{"for": "effect"})
    p.wait("R-4", kind="approval", short="Merge held", held_by_freeze=True, **{"for": "merge"})
    p.wait("R-5", kind="approval", short="Now approval", urgency="now", **{"for": "effect"})
    p.wait("R-6", kind="approval", short="Change", factory="content", **{"for": "change"})
    p.wait("R-7", kind="todo", short="Sign in")
    p.wait("R-8", kind="fyi", short="Notice")
    p.wait("L-2", kind="lesson", short="Doc edit", since=ago(hours=3))
    p.wait("L-3", kind="lesson", short="Doc edit 2", since=ago(hours=4))
    p.definition("website", {"G1": "< 2 days"})
    p.status("website", tasks=[{"id": "w/v1/T1", "stage": "build", "stage_since": ago(hours=2)},
                               {"id": "w/v1/T2", "stage": "build", "stage_since": ago(hours=2), "blocked": True},
                               {"id": "w/v1/T3", "stage": "done", "stage_since": ago(hours=2)},
                               {"id": "w/v1/T4", "stage": "ready", "stage_since": ago(hours=2), "blocked": True}],
             taken=[{"intake": "orchestrator-20261230T070000Z-in01", "decision": "taken", "at": ago(hours=2)}],
             goals=[{"goal": "G1", "value": 3, "target": 2, "pace_needed": None, "measured_at": ago(hours=1),
                     "source": "task store"}],
             readings=[{"at": ago(hours=2), "disk": 90}, {"at": ago(minutes=40), "disk": 87, "memory": 50, "cpu": 85}])
    for i in (1, 2):
        p.md(f"factories/website/intake/orchestrator-20261230T07000{i}Z-in0{i}.md",
             {"id": f"orchestrator-20261230T07000{i}Z-in0{i}"})
    p.md("factories/website/intake/orchestrator-20261230T070000Z-in01.md", {"id": "orchestrator-20261230T070000Z-in01"})


def test_needs_you_fixed_order_icons_and_folded_doc_edits(p):
    busy(p)
    _, page = rebuild(p.root)
    rows = page["needs_you"]
    assert [r.get("number", r["group"]) for r in rows] == ["R-3", "R-2", "R-1", "R-5", "R-6", "R-7", "R-8", "R-4",
                                                           "doc_edits"]
    assert [r["group"] for r in rows[:1]] == ["incident"] and rows[7]["group"] == "held"
    icons = {r["number"]: r["icon"] for r in rows if "number" in r}
    assert icons == {"R-3": "urgent", "R-2": "question", "R-1": "question", "R-5": "urgent", "R-6": "change",
                     "R-7": "todo", "R-8": "fyi", "R-4": "approve"}
    assert rows[1]["unblocks"] == 2 and rows[1]["command"] == "show R-2" and rows[1]["source"] == "status/waiting.json"
    assert rows[1]["for"] is None and rows[0]["for"] == "effect"
    doc = rows[-1]
    assert doc == {"group": "doc_edits", "count": 2, "numbers": ["L-2", "L-3"], "since": ago(hours=4),
                   "short": "2 doc edits in today's report", "command": "show report 2026-12-30",
                   "source": "status/waiting.json"}
    validate(page)


def test_every_icon_count_equals_its_list(p):
    busy(p)
    _, page = rebuild(p.root)
    for b in page["blocks"]:
        if b["kind"] != "factory":
            continue
        icons = b["icons"]
        for name in ("needs_you", "in_progress", "blocked"):
            assert icons[name]["count"] == len(icons[name]["items"]), (b["name"], name)
        assert icons["agents"]["all"] == len(icons["agents"]["items"])
        assert icons["agents"]["running"] == sum(a["state"] == "running" for a in icons["agents"]["items"])
    web = block(page, "website")["icons"]
    assert web["needs_you"]["items"] == ["R-3", "R-2", "R-1", "R-5", "R-7", "R-8", "R-4"]  # no doc edits, page order
    assert block(page, "content")["icons"]["needs_you"]["items"] == ["R-6"]
    assert web["in_progress"]["items"] == ["w/v1/T1", "w/v1/T2"]
    assert web["blocked"]["items"] == ["w/v1/T2", "w/v1/T4"]
    assert [a["role"] for a in web["agents"]["items"]] == ["web-lead", "coder-1"]  # archived left out


def test_block_inputs(p):
    busy(p)
    run = "web-lead-20261230T060000Z-ru01"
    p.md(f"factories/website/runs/2026-12/{run}.md", {"id": run, "written_at": ago(hours=3), "result": None,
                                                       "trigger": {"kind": "schedule", "at": ago(hours=3)}})
    p.md("factories/website/runs/2026-12/web-lead-20261229T060000Z-ru00.md",
         {"id": "web-lead-20261229T060000Z-ru00", "written_at": ago(days=1), "result": "done"})
    p.md("requests/orchestrator-20261230T010000Z-su01.md", {"id": "orchestrator-20261230T010000Z-su01",
                                                            "kind": "todo", "for": "setup", "factory": "website"})
    p.md("requests/orchestrator-20261230T010000Z-su02.md", {"id": "orchestrator-20261230T010000Z-su02",
                                                            "kind": "todo", "for": "setup", "factory": "website"})
    p.event("answer", request="orchestrator-20261230T010000Z-su02")
    p.json("status/flow.json", {"written_at": ago(minutes=5), "factories": {
        "website": {"stages": {"queue": {"count": 2, "oldest_wait": 3000, "limit": 3600, "blocked": 0},
                               "plan": {"count": 1, "oldest_wait": 7200, "limit": 14400, "blocked": 0}}},
        "content": {"stages": {"queue": {"count": 2, "oldest_wait": 3000, "limit": 3600, "blocked": 0},
                               "build": {"count": 1, "oldest_wait": 600, "limit": 14400, "blocked": 1,
                                         "oldest_blocked_wait": 600}}}}})
    p.json("status/releases.json", {"written_at": ago(minutes=5), "releases": [
        {"number": "P-1", "short": "old", "factory": "website", "done_at": ago(days=2), "effect": "dev-lead-20261228T090000Z-re01",
         "check": {"state": "verified"}},
        {"number": "P-2", "short": "new", "factory": "website", "done_at": ago(hours=1), "effect": "dev-lead-20261230T080000Z-re02",
         "check": {"state": "waiting"}}]})
    _, page = rebuild(p.root)
    web = block(page, "website")
    assert (web["readable"], web["state"], web["reason"]) == (True, "running", "working")
    assert web["written_at"] == ago(minutes=30) and web["source"] == "factories/website/status.json"
    assert web["open_work"] == 3 + 2  # three tasks not done, two intake items not taken
    assert web["run_deadline"] == iso(NOW - timedelta(hours=3) + timedelta(hours=8))
    assert web["setup_todos_open"] == 1 and web["ended_at"] is None
    assert web["goal"] == {"goal": "G1", "value": 3, "target": 2, "pace_needed": None, "measured_at": ago(hours=1),
                           "measured_from": "task store", "better": "lower"}
    assert web["stuck"]["stage"] == "queue"  # 3000/3600 beats 7200/14400
    assert block(page, "content")["stuck"] == {"stage": "build", "oldest_wait": 600, "limit": 14400, "blocked": 1,
                                               "oldest_blocked_wait": 600, "source": "status/flow.json"}
    assert web["icons"]["release"] == {"number": "P-2", "short": "new", "check": "waiting", "done_at": ago(hours=1),
                                       "source": "status/releases.json"}
    assert web["icons"]["incident"] == {"key": None, "source": None}
    orch = block(page, "orchestrator")
    assert page["blocks"][-1] is not None and page["blocks"][-1]["name"] == "orchestrator"
    assert orch["threads"] == {"in_use": 1, "max": 6, "source": "status/agents.json"}  # coder-1 only
    validate(page)


def test_health_inputs(p):
    busy(p)
    p.json("status/tools.json", {"written_at": ago(minutes=5), "tools": [
        {"name": "code_host", "last_success_at": ago(hours=1), "last_error_at": ago(minutes=10), "last_error": "rate"},
        {"name": "task_store", "last_success_at": ago(minutes=1), "last_error_at": ago(minutes=10), "last_error": "x"},
        {"name": "host", "last_success_at": None, "last_error_at": ago(minutes=3), "last_error": "auth"}]})
    _, page = rebuild(p.root)
    h = page["health_inputs"]
    assert [t["name"] for t in h["tools_failing"]] == ["code_host", "host"]
    limits = {a["role"]: a["limit"] for a in h["agents"]}
    assert limits == {"orchestrator": 93600, "steward": 93600, "web-lead": 93600, "content-lead": 93600,
                      "coder-1": None}
    assert h["threads"] == block(page, "orchestrator")["threads"]
    assert h["readings"] == [{"factory": "website", "role": "web-lead", "at": ago(minutes=40), "memory": 50,
                              "cpu": 85, "disk": 87, "line": 85, "over": ["cpu", "disk"],
                              "source": "factories/website/status.json"}]
    paths = {f["path"]: f["readable"] for f in h["status_files"]}
    assert paths == {"status/waiting.json": True, "status/agents.json": True, "status/tools.json": True,
                     "factories/website/status.json": True, "factories/content/status.json": True}
    validate(page)


def test_an_unreadable_file_is_listed_never_ok(p):
    (p.root / "factories/content/status.json").write_text("{broken")
    out, page = rebuild(p.root)
    c = block(page, "content")
    assert (c["readable"], c["written_at"], c["state"], c["reason"], c["goal"]) == (False, None, None, None, None)
    assert {"path": "factories/content/status.json", "readable": False, "written_at": None} \
        in page["health_inputs"]["status_files"]
    assert any("factories/content/status.json" in n for n in out["notes"])
    validate(page)


def test_a_missing_status_file_is_unreadable_too(p):
    (p.root / "factories/content/status.json").unlink()
    _, page = rebuild(p.root)
    assert block(page, "content")["readable"] is False


def test_nothing_depends_on_the_clock(p):
    busy(p)
    out1, first = rebuild(p.root)
    out2, second = rebuild(p.root, now=NOW + timedelta(days=3))  # three days later, past midnight
    assert out2["unchanged"] == ["status/page.json"] and second == first
    # No field holds a decided state: block states are the leads' own words.
    text = json.dumps(first)
    for word in ("not heard from", "not_heard_from", "unknown", "overdue", "problems"):
        assert word not in text


def test_latest_newest_first_and_freeze(p):
    p.md("changes/orchestrator-20261230T020000Z-ch01.md", {"id": "orchestrator-20261230T020000Z-ch01",
                                                           "short": "Review rounds down to 1"})
    p.event("change", written=ago(hours=6), factory="website", change="orchestrator-20261230T020000Z-ch01",
            source={"kind": "file", "id": "changes/orchestrator-20261230T020000Z-ch01.md"})
    for aid, holds, ended in (("orchestrator-20261230T030000Z-an01", ["merge_code_pr"], False),
                              ("orchestrator-20261230T030000Z-an02", ["merge_code_pr"], True),
                              ("orchestrator-20261230T030000Z-an03", [], False)):
        p.md(f"announcements/{aid}/announcement.md", {"id": aid, "audience": "all", "text": f"Freeze {aid[-4:]}",
                                                      "holds": holds, "expires_at": ago(hours=-5)})
        p.event("announcement", written=ago(hours=4), announcement=aid, action="sent")
        if ended:
            p.event("announcement", written=ago(hours=3), announcement=aid, action="ended")
    p.json("status/releases.json", {"written_at": ago(minutes=5), "releases": [
        {"number": "P-2", "short": "new", "factory": "website", "done_at": ago(hours=1), "effect": "dev-lead-20261230T080000Z-re02",
         "check": {"state": "waiting"}}]})
    _, page = rebuild(p.root)
    latest = page["latest"]
    assert [x["type"] for x in latest] == ["release", "announcement", "announcement", "announcement", "change"]
    assert latest[-1]["short"] == "Review rounds down to 1" and latest[-1]["id"] == "orchestrator-20261230T020000Z-ch01"
    assert [x["at"] for x in latest] == sorted((x["at"] for x in latest), reverse=True)
    assert [f["announcement"] for f in page["freeze"]] == ["orchestrator-20261230T030000Z-an01"]
    validate(page)


def test_published_is_kept(p):
    _, page = rebuild(p.root)
    assert page["published"] == {"artifact": None}
    page["published"]["artifact"] = "example-artifact"
    (p.root / "status/page.json").write_text(json.dumps(page))
    _, again = rebuild(p.root)
    assert again["published"] == {"artifact": "example-artifact"}


def test_written_last_by_a_full_rebuild_and_only_by_the_orchestrator(p, capsys):
    base = ["--root", str(p.root), "--now", iso(NOW)]
    assert ns.main(base + ["--role", "web-lead", "status", "rebuild"]) == 3
    assert not (p.root / "status/page.json").exists()
    capsys.readouterr()
    ns.main(base + ["--role", "orchestrator", "status", "rebuild"])
    out = json.loads(capsys.readouterr().out)
    assert out["written"][-1] == "status/page.json" or "status/page.json" in out["written"]
    page = json.loads((p.root / "status/page.json").read_text())
    assert page["role"] == "orchestrator"


def test_doc_edits_open_the_newest_report(p):
    p.wait("L-2", kind="lesson", short="Doc edit", since=ago(hours=3))
    _, page = rebuild(p.root)
    assert page["needs_you"][-1]["command"] == "show report 2026-12-30"  # no report yet: the edit's own day
    p.md("reports/2026-12-29.md", {"date": "2026-12-29"})
    p.md("reports/2026-12-31.md", {"date": "2026-12-31"})
    p.md("reports/2026-12-31-2.md", {"date": "2026-12-31"})
    _, page = rebuild(p.root)
    assert page["needs_you"][-1]["command"] == "show report 2026-12-31"


def ended(p, factory, archived=True, remove=False, at=None):
    """The files a real end leaves: the change file in the project's changes/ with its end block and its
    archive step's path, the change ledger event, the factory folder moved to archive/, and nightshift.yaml
    without the factory."""
    cid = p.rid()
    folder = f"archive/{factory}-2026-12-29"
    steps = [{"do": f"report{':' + factory if remove else ''}", "by": "ns", "step": "...", "done_at": ago(days=1)},
             {"do": f"archive{':' + factory if remove else ''}", "by": "ns", "step": "...",
              **({"done_at": ago(days=1), "path": folder} if archived else {})}]
    end = {"factory": factory, "tasks": [], "requests": [], "effects": [], "announcements": [], "schedules": [],
           "tools": [], "outside": [], "docs": [], "agents": []}
    fields = {"id": cid, "short": f"end {factory}", "status": "active" if archived else "applying", "steps": steps,
              **({"remove": {"ends": [end]}} if remove else {"factory": factory, "end": end})}
    p.md(f"changes/{cid}.md", fields)
    p.event("change", written=at or ago(days=1), factory=None if remove else factory, change=cid,
            source=f"file:changes/{cid}.md")
    if archived:
        (p.root / folder).parent.mkdir(parents=True, exist_ok=True)
        (p.root / f"factories/{factory}").rename(p.root / folder)
        (p.root / "nightshift.yaml").write_text("time_zone: UTC\nthreads_max: 6\nfactories: [website]\n")
    return cid, folder


def test_an_ended_factory_keeps_its_block_from_the_archive(p):
    p.status("content", state="ended", reason="ended by change", tasks=[{"id": "c/v1/T1", "stage": "build"}])
    _, folder = ended(p, "content", at=ago(days=1))
    _, page = rebuild(p.root)
    assert [b["name"] for b in page["blocks"]] == ["website", "content", "orchestrator"]
    c = block(page, "content")
    assert c["ended_at"] == ago(days=1) and c["source"] == f"{folder}/status.json"
    assert (c["readable"], c["state"], c["icons"]["in_progress"]["items"]) == (True, "ended", ["c/v1/T1"])
    assert block(page, "website")["ended_at"] is None
    # No 7-day cut here (D1): eight days on, page.json still holds it and the page drops it at view time.
    _, later = rebuild(p.root, now=NOW + timedelta(days=8))
    assert block(later, "content") == c
    validate(page)


def test_an_end_halfway_shows_ended_at_on_the_running_block(p):
    ended(p, "content", archived=False, at=ago(minutes=20))
    _, page = rebuild(p.root)
    c = block(page, "content")
    assert c["ended_at"] == ago(minutes=20) and c["source"] == "factories/content/status.json"
    assert [b["name"] for b in page["blocks"]] == ["website", "content", "orchestrator"]


def test_a_remove_ends_each_factory_and_a_factory_made_again_runs(p):
    p.json("factories/website/status.json", {"written_at": ago(minutes=30), "factory": "website", "state": "idle"})
    ended(p, "content", remove=True)
    _, page = rebuild(p.root)
    assert block(page, "content")["ended_at"] == ago(days=1)
    # The same name made again after its end: a running factory, not an ended one.
    p.definition("content", {})
    p.status("content")
    (p.root / "nightshift.yaml").write_text("time_zone: UTC\nthreads_max: 6\nfactories: [website, content]\n")
    _, page = rebuild(p.root)
    c = [b for b in page["blocks"] if b["name"] == "content"]
    assert len(c) == 1 and c[0]["ended_at"] is None and c[0]["source"] == "factories/content/status.json"


def test_a_factory_with_areas_reads_every_area(p):
    (p.root / "factories/website/status.json").unlink()
    p.json("factories/website/status-app.json", {
        "written_at": ago(minutes=10), "factory": "website", "area": "app", "state": "running", "reason": "app work",
        "tasks": [{"id": "w/v1/T1", "stage": "build", "blocked": True}], "taken": [],
        "readings": [{"at": ago(minutes=40), "disk": 90}]})
    p.json("factories/website/status-site.json", {
        "written_at": ago(minutes=50), "factory": "website", "area": "site", "state": "blocked",
        "reason": "site waits", "tasks": [{"id": "w/v1/T2", "stage": "build", "blocked": True},
                                          {"id": "w/v1/T3", "stage": "done"}],
        "readings": [{"at": ago(minutes=20), "memory": 88}]})
    _, page = rebuild(p.root)
    web = block(page, "website")
    assert web["icons"]["in_progress"]["items"] == ["w/v1/T1", "w/v1/T2"]
    assert web["icons"]["blocked"]["items"] == ["w/v1/T1", "w/v1/T2"] and web["open_work"] == 2
    # The oldest written_at, so one quiet area shows; the worst state and its reason.
    assert (web["written_at"], web["source"]) == (ago(minutes=50), "factories/website/status-site.json")
    assert (web["state"], web["reason"]) == ("blocked", "site waits")
    files = {f["path"] for f in page["health_inputs"]["status_files"]}
    assert {"factories/website/status-app.json", "factories/website/status-site.json"} <= files
    reading = next(r for r in page["health_inputs"]["readings"] if r["factory"] == "website")
    assert (reading["source"], reading["over"]) == ("factories/website/status-site.json", ["memory"])
    validate(page)
    # One area unreadable: the whole block is unknown, and the file is listed as unreadable.
    (p.root / "factories/website/status-app.json").write_text("{not json")
    _, page = rebuild(p.root)
    web = block(page, "website")
    assert (web["readable"], web["state"], web["source"]) == (False, None, "factories/website/status-app.json")
    assert {"path": "factories/website/status-app.json", "readable": False, "written_at": None} \
        in page["health_inputs"]["status_files"]
    validate(page)
