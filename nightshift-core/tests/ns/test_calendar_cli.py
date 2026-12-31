"""`ns.py calendar` (calendar plan T2, acceptance check 3).

Refused with exit 3: a calendar outside the caller's factory scope, a write by a role that isn't
the calendar's lead, a role of another factory reading or writing it, and any write to a
calendar whose adapter is `shared: true`. Any role of the factory reads. Every value is made up.
"""
import json
import shutil
from pathlib import Path

import pytest

from ns_helpers import agent, write_agents

CORE = Path(__file__).resolve().parents[2]
FILES = CORE / "adapters" / "calendar" / "files"

CONTENT = {"tools": {"cal": {"role": "calendar"}, "code": {"role": "code_host"}},
           "scope": {"cal": ["Content calendar", "Release dates"]}, "areas": []}
WEBSITE = {"tools": {"cal": {"role": "calendar"}}, "scope": {"cal": ["Content calendar"]}, "areas": []}


@pytest.fixture
def cal(run, ns_root, effective_stub):
    (ns_root / "nightshift.yaml").write_text("services:\n  calendar: files\n")
    effective_stub.update({"content": json.loads(json.dumps(CONTENT)), "website": json.loads(json.dumps(WEBSITE))})
    write_agents(ns_root, [
        agent("orchestrator", "orchestrator", None, 1),
        agent("content-lead", "lead", "content", 1),
        agent("writer-1", "worker", "content"),
        agent("site-lead", "lead", "website", 1),
    ])

    def _cal(role, sub, *args, factory="content", tool="cal"):
        return run("--role", role, "calendar", sub, *args, "--factory", factory, "--tool", tool)
    _cal.configs = effective_stub
    return _cal


def add(cal, role="content-lead", name="Content calendar", start="2027-01-30", **kw):
    return cal(role, "add", "--calendar", name, "--title", kw.pop("title", "Spring post"), "--start", start,
               *[x for k, v in kw.items() for x in (f"--{k}", v)])


def test_the_lead_writes_and_any_role_of_the_factory_reads(cal):
    code, out = add(cal, ref="spring/v1/T3")
    assert code == 0, out
    eid = out["id"]
    for role in ("content-lead", "writer-1"):
        code, got = cal(role, "get", eid)
        assert code == 0 and got["entry"]["title"] == "Spring post" and got["entry"]["refs"] == ["spring/v1/T3"]
        code, listed = cal(role, "list", "--calendar", "Content calendar", "--from", "2027-01-01", "--to", "2027-02-28")
        assert code == 0 and [e["id"] for e in listed["entries"]] == [eid]
    code, out = cal("content-lead", "update", eid, "--status", "confirmed")
    assert code == 0 and out["entry"]["status"] == "confirmed"
    code, out = cal("content-lead", "cancel", eid, "--reason", "moved")
    assert code == 0 and out["entry"]["status"] == "cancelled"


@pytest.mark.parametrize("sub", ["add", "update", "cancel"])
def test_a_write_by_a_role_that_isnt_the_lead_is_refused(cal, sub):
    _, out = add(cal)
    eid = out["id"]
    if sub == "add":
        code, out = add(cal, role="writer-1")
    elif sub == "update":
        code, out = cal("writer-1", "update", eid, "--title", "Mine now")
    else:
        code, out = cal("writer-1", "cancel", eid, "--reason", "no")
    assert code == 3, out
    assert "only content's lead writes" in out["error"]["message"]
    assert cal("writer-1", "get", eid)[1]["entry"]["title"] == "Spring post"


def test_a_calendar_outside_the_scope_is_refused(cal):
    code, out = add(cal, name="Secret plans")
    assert code == 3 and "isn't in content's scope" in out["error"]["message"], out
    code, out = cal("writer-1", "list", "--calendar", "Secret plans", "--from", "2027-01-01", "--to", "2027-01-31")
    assert code == 3, out


def test_another_factorys_role_neither_reads_nor_writes(cal):
    _, out = add(cal)
    eid = out["id"]
    code, out = cal("site-lead", "get", eid)
    assert code == 3 and "not a role of content" in out["error"]["message"], out
    code, out = cal("site-lead", "list", "--calendar", "Content calendar", "--from", "2027-01-01", "--to", "2027-01-31")
    assert code == 3, out
    code, out = add(cal, role="site-lead")
    assert code == 3, out
    code, out = cal("orchestrator", "get", eid)
    assert code == 3, out  # no role outside the factory, the orchestrator included


def test_the_same_name_in_another_factory_is_its_own_calendar(cal):
    add(cal, title="Ours")
    code, out = cal("site-lead", "add", "--calendar", "Content calendar", "--title", "Theirs", "--start", "2027-01-30",
                    factory="website")
    assert code == 0, out
    code, out = cal("site-lead", "list", "--calendar", "Content calendar", "--from", "2027-01-01", "--to", "2027-01-31",
                    factory="website")
    assert [e["title"] for e in out["entries"]] == ["Theirs"]


def test_with_areas_only_the_holding_areas_lead_writes(cal, ns_root):
    cal.configs["content"]["areas"] = [{"name": "posts", "lead": "posts-lead", "scope": {"cal": ["Content calendar"]}},
                                       {"name": "releases", "lead": "rel-lead", "scope": {"cal": ["Release dates"]}}]
    write_agents(ns_root, [agent("posts-lead", "lead", "content", 1, area="posts"),
                           agent("rel-lead", "lead", "content", 1, area="releases")])
    code, out = add(cal, role="rel-lead")
    assert code == 3 and "the lead of area posts" in out["error"]["message"], out
    code, out = add(cal, role="posts-lead")
    assert code == 0, out
    code, out = add(cal, role="rel-lead", name="Release dates")
    assert code == 0, out
    code, out = cal("rel-lead", "get", out["id"])
    assert code == 0, out


def test_every_write_to_a_shared_calendar_is_refused_and_reads_work(cal, ns_root, monkeypatch, tmp_path):
    shared = tmp_path / "test-adapters" / "calendar" / "shared-example"
    shared.mkdir(parents=True)
    shutil.copy(FILES / "adapter.py", shared / "adapter.py")
    man = (FILES / "adapter.yaml").read_text().replace("adapter: files", "adapter: shared-example").replace(
        "shared: false", "shared: true")
    assert "shared: true" in man
    (shared / "adapter.yaml").write_text(man)
    from nslib import adapters
    real = adapters.search_dirs
    monkeypatch.setattr(adapters, "search_dirs", lambda role: [tmp_path / "test-adapters" / role] + real(role))

    _, out = add(cal)  # through the files adapter, before the switch
    eid = out["id"]
    cal.configs["content"]["tools"]["cal"]["adapter"] = "shared-example"
    code, out = add(cal)
    assert code == 3 and "shared with people outside the project" in out["error"]["message"], out
    assert cal("content-lead", "update", eid, "--title", "x")[0] == 3
    assert cal("content-lead", "cancel", eid, "--reason", "x")[0] == 3
    code, out = cal("writer-1", "get", eid)
    assert code == 0 and out["entry"]["status"] == "planned"


def test_bad_values_and_tools(cal):
    assert add(cal, start="March 2")[0] == 2
    assert add(cal, start="2027-03-02T15:00:00")[0] == 2  # a timestamp needs its offset
    assert add(cal, status="deleted")[0] == 2
    assert cal("content-lead", "add", "--calendar", "Content calendar", "--title", "x", "--start", "2027-01-30",
               tool="code")[0] == 2
    assert cal("content-lead", "add", "--calendar", "Content calendar", "--title", "x", "--start", "2027-01-30",
               tool="nope")[0] == 4
    assert cal("writer-1", "get", "content-lead-20270130T090000Z-zzzz")[0] == 4
