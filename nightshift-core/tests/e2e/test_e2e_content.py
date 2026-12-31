"""S12 end to end: a content factory's week, from the packaged skill (content-type, acceptance check 4).

From the unpacked zip, in a project with no repo and no code host, set up with ``/factory init`` and
``/factory new content`` from the packaged ``types/content/``, with the calendar's files adapter and a
made-up drive connector:

1. the owner's post request becomes an intake item;
2. the lead drafts a card plan and freezes it; the orchestrator checks it when the owner answers on the
   card, writes the approval, and the lead creates the tasks;
3. the lead adds one calendar entry per item, through the calendar's files adapter;
4. a writer drafts the post in the drive and reports its hash;
5. the owner approves that package; the orchestrator writes the intent for the owner-only step and,
   when the lead asks, records the owner's publish with ``effect done-by-owner``; the lead marks the
   entry done;
6. the post-checker, on another model, checks it live.

Then the refusals: a writer adding a calendar entry, and any agent calling publish (writing the intent
or recording the owner's step). The writer of each step is checked, and the ledger kinds come in order.
The drive is a folder in the scratch space; every id and value is made up.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from e2e_support import CARD, SOURCE, Project, block, build_and_unpack, fm

PRINCIPLES = "# Principles\n\n| Id | Rule |\n|---|---|\n| P1 | Keep it simple. |\n| P6 | Evidence first. |\n"

NIGHTSHIFT = """skill: nightshift-core 0.1
time_zone: UTC
repos: []
services:
  task_store: files
  calendar: files
threads_max: 6
incident_slots: 1
steward: "07:00"
models:
  default: opus
  reviewer: fable
factories: []
"""

FACTORY = """factory: social
tools:
  drive:
    connector: example_drive
"""

F = "social"
LEAD = "content-lead"
WRITER = "writer"
CHECKER = "post-checker"
AGENTS = (LEAD, WRITER, CHECKER)
CALENDAR = "Content calendar"
SLUG = "launch-week"
POST_URL = "https://social.example/acme/posts/1"
OWNER_SAYS = "message:cmsg_01OwnerPublished"

DESIGN = f"""---
plan: {SLUG}
version: 1
factory: {F}
area: posts
lead: {LEAD}
---

# Launch week

## Goal and why

One post that tells people the launch is live.

## Open decisions

None.
"""

WORK_PLAN = f"""---
plan: {SLUG}
version: 1
---

# Work plan: launch week (v1)

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Draft the launch post | build | drive:Content/launch/post.md | | every claim has a source (C3) | S |
| T2 | Check the launch post | review | | T1 | the post-checker passes it on another model | S |

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 3 | 2 | 6h |
"""

POST = """# We're live

The launch is out today. [source: Content/launch/brief.md]

Voice: context doc voice v2.
"""


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


def init(p: Project) -> None:
    out = p.ok("orchestrator", "init", body=fm({"short": "Set up nightshift"},
                                               block("nightshift.yaml", NIGHTSHIFT) + "\n"
                                               + block("principles.md", PRINCIPLES, "markdown")))
    change = {"id": out["change"], "hash": out["hash"], "short": "Set up nightshift",
              "path": f"changes/{out['change']}.md"}
    p.validate(change["id"])
    p.approve_change(change)
    p.drive(change["id"], {"orchestrator": (None, None), "steward": (None, None)})


@pytest.fixture
def week(tmp_path, skill):
    """A running content factory: init, /factory new content, and its three roles in agents.json."""
    p = Project(tmp_path, skill)
    init(p)
    tdir = p.skill / "types" / "content"
    assert (tdir / "type.yaml").is_file(), "the release zip carries the content type"
    out = p.ok("orchestrator", "change", "propose", "--factory", F,
               body=fm({"command": "/factory new content", "short": "New content factory",
                        "type_from": str(tdir), "type_source": SOURCE},
                       block(f"factories/{F}/factory.yaml", FACTORY)))
    assert out["class"] == "loosen"
    p.validate(out["id"])
    p.approve_change(out)
    p.drive(out["id"], {LEAD: (F, "lead")})
    pinned = (p.root / "factories" / F / "type" / "type.yaml").read_text()
    assert "type: content\n" in pinned and "approved_by: card" in pinned
    # The lead's thread is recorded with its area, as roles/orchestrator.md says; the calendar's writer is
    # the lead of the area whose scope holds it.
    for role, kind, model in ((LEAD, "lead", "opus"), (WRITER, "worker", "opus"), (CHECKER, "reviewer", "fable")):
        p.ok("orchestrator", "agents", "set", role, "--thread", f"cmsg_01Example{role.replace('-', '')}",
             "--model", model, "--factory", F, "--area", "posts", "--kind", kind)
    p.drive_dir = tmp_path / "drive"
    return p


# --------------------------------------------------------------------------
# helpers


def kinds_since(p: Project, count: int) -> list:
    return [(e["kind"], e["role"]) for e in p.events()[count:]]


def cal(p: Project, role: str, *args):
    return p.run(role, "calendar", *args, "--factory", F, "--tool", "calendar")


def approve_on_card(p: Project, rid: str, for_: str, hash_: str, **fields):
    body = fm({"request": rid, "for": for_, "approved_by": "owner", "option": "Approve", **fields})
    return p.ok("orchestrator", "ledger", "append", "approval", "--factory", F, "--source", CARD,
                "--hash", hash_, body=body)["id"]


def publish_args(package_hash: str, approval: str) -> list:
    return ["effect", "intent", "publish_post", "--factory", F,
            "--key", f"post_id={SLUG}-T1,package_hash={package_hash}",
            "--content-hash", package_hash, "--approval", approval]


def plan_and_tasks(p: Project) -> dict:
    """Steps 1 and 2: the intake item, then a card plan frozen, checked, approved and turned into tasks."""
    eff = p.ok("orchestrator", "config", "effective", "--factory", F)["effective"]
    entry = next(e for e in eff["intake"] if e["kind"] == "post-request")
    fields = {"what": "A launch post", "audience": "current users", "publish-by": "2027-01-05"}
    assert sorted(entry["needs"]) == sorted(fields)
    intake = p.ok("orchestrator", "record", "write", "intake", "--factory", F, body=fm({
        "kind": "request", "intake_kind": "post-request", "source": "message:cmsg_01OwnerAsks",
        "trust": "trusted", "fields": fields, "filed_by": "orchestrator", "received_at": "2026-12-30T10:00:00Z"}))

    folder = p.root / "factories" / F / "plans" / SLUG
    folder.mkdir(parents=True)
    (folder / "design.md").write_text(DESIGN)
    (folder / "work-plan.md").write_text(WORK_PLAN)
    (folder / "decisions.md").write_text("# Decisions\n\nNone yet.\n")
    for role in ("orchestrator", WRITER):
        code, out = p.run(role, "plan", "freeze", "--factory", F, "--slug", SLUG, "--lead-number", "1")
        assert code == 3, (role, out)
    hashes = p.ok(LEAD, "plan", "freeze", "--factory", F, "--slug", SLUG, "--lead-number", "1")["hashes"]

    from_plan = ["tasks", "from-plan", "--factory", F, "--plan", str(folder / "v1" / "work-plan.md"),
                 "--slug", SLUG, "--version", "1", "--lead-number", "1"]
    code, out = p.run(LEAD, *from_plan)
    assert code == 3 and any("hands-on" in r for r in out["approval_needed"]), out

    rid = p.request(LEAD, {"kind": "approval", "short": f"Approve plan {SLUG} v1", "for": "plan",
                           "plan": f"{SLUG}/v1", "hashes": hashes, "what": f"Start plan {SLUG} v1",
                           "evidence": [f"file:factories/{F}/plans/{SLUG}/v1/design.md",
                                        f"file:factories/{F}/plans/{SLUG}/v1/work-plan.md"],
                           "undo": "close the plan's tasks", "expires_at": "2027-01-06T10:00:00Z"}, F)
    assert re.fullmatch(r"R-\d+", p.ask_owner(rid, hashes[-1]["hash"]))
    checked = p.ok("orchestrator", "plan", "check", "--factory", F, "--slug", SLUG, "--version", "1",
                   "--request", rid)
    assert checked["matches"] is True
    plan_approval = approve_on_card(p, rid, "plan", hashes[-1]["hash"], hashes=hashes)
    made = p.ok(LEAD, *from_plan)
    assert made["created"] == [f"{SLUG}/v1/T1", f"{SLUG}/v1/T2"] and made["approval"] == plan_approval
    return {"intake": intake["id"], "plan_approval": plan_approval}


def add_entry(p: Project) -> str:
    """Step 3: the lead adds the item's calendar entry before any writer starts (C5)."""
    code, out = cal(p, LEAD, "add", "--calendar", CALENDAR, "--title", "Launch post",
                    "--start", "2027-01-05", "--ref", f"{SLUG}/v1/T1", "--ref", f"{SLUG}/v1")
    assert code == 0, out
    entry = cal(p, LEAD, "get", out["id"])[1]["entry"]
    assert entry["status"] == "planned" and entry["updated_by"] == LEAD
    assert out["path"].startswith(f"factories/{F}/calendars/content-calendar/2027-01/")
    return out["id"]


def draft(p: Project) -> str:
    """Step 4: a writer drafts the post under its drive path and reports the package's hash."""
    post = p.drive_dir / "Content" / "launch" / "post.md"
    post.parent.mkdir(parents=True)
    post.write_text(POST)
    return p.ok(WRITER, "hash", post)["hash"]


def publish_request(p: Project, package_hash: str) -> str:
    rid = p.request(LEAD, {"kind": "approval", "short": "Publish the launch post", "for": "effect",
                           "hash": package_hash, "effect_type": "publish_post", "plan": f"{SLUG}/v1",
                           "what": "Publish the launch post package", "evidence": ["drive:Content/launch/post.md"],
                           "undo": "Delete the post", "expires_at": "2027-01-06T10:00:00Z"}, F)
    p.ask_owner(rid, package_hash)
    return rid


# --------------------------------------------------------------------------
# the week


def test_a_content_factorys_week(week):
    p = week
    start = len(p.events())
    plan_and_tasks(p)
    entry = add_entry(p)
    listed = cal(p, WRITER, "list", "--calendar", CALENDAR, "--from", "2027-01-01", "--to", "2027-01-07")
    assert listed[0] == 0 and [e["id"] for e in listed[1]["entries"]] == [entry], "any role of F reads"
    package = draft(p)

    # Step 5: the owner approves the package on a card; the intent is the orchestrator's (owner-only step).
    rid = publish_request(p, package)
    approval = approve_on_card(p, rid, "effect", package)
    code, out = p.run(LEAD, *publish_args(package, approval))
    assert code == 3, out
    intent = p.ok("orchestrator", *publish_args(package, approval))["intent"]

    # The owner publishes by hand; the lead asks, and the orchestrator records it, citing the owner's message.
    done = p.ok("orchestrator", "effect", "done-by-owner", intent, "--source", OWNER_SAYS,
                "--set", f"url={POST_URL}", "--set", f"content_hash={package}")
    assert done["content_matches"] is True
    code, out = cal(p, LEAD, "update", entry, "--status", "done")
    assert code == 0 and out["entry"]["status"] == "done", out

    # Step 6: only a reviewer checks it, never the lead.
    check = ["effect", "check", intent, "--result", "verified", "--source", f"url:{POST_URL}",
             "--set", "note=live signed out", "--set", f"content_hash={package}"]
    code, out = p.run(LEAD, *check)
    assert code == 3, out
    p.ok(CHECKER, *check)
    left = p.ok("orchestrator", "effect", "open", "--factory", F)
    assert left["open"] == [] and left["unchecked"] == [] and left["due"] == []

    events = p.events()[start:]
    assert [(e["kind"], e["role"]) for e in events if e.get("factory") == F and e["kind"] != "change"] == [
        ("asked", "orchestrator"), ("approval", "orchestrator"),
        ("asked", "orchestrator"), ("approval", "orchestrator"),
        ("intent", "orchestrator"), ("done-by-owner", "orchestrator"), ("verified", CHECKER),
    ], events


# --------------------------------------------------------------------------
# the refusals


def test_a_writer_never_writes_the_calendar(week):
    p = week
    plan_and_tasks(p)
    entry = add_entry(p)
    before = sorted(x.relative_to(p.root) for x in (p.root / "factories" / F / "calendars").rglob("*"))
    for args in (("add", "--calendar", CALENDAR, "--title", "My own slot", "--start", "2027-01-06"),
                 ("update", entry, "--status", "done"),
                 ("cancel", entry, "--reason", "not mine to drop")):
        for role in (WRITER, CHECKER):
            code, out = cal(p, role, *args)
            assert code == 3, (role, args, out)
    after = sorted(x.relative_to(p.root) for x in (p.root / "factories" / F / "calendars").rglob("*"))
    assert after == before
    assert cal(p, LEAD, "get", entry)[1]["entry"]["status"] == "planned"


def test_no_agent_publishes(week):
    p = week
    plan_and_tasks(p)
    package = draft(p)
    approval = approve_on_card(p, publish_request(p, package), "effect", package)
    before = len(p.events())
    for role in AGENTS:
        code, out = p.run(role, *publish_args(package, approval))
        assert code == 3, (role, out)
    assert kinds_since(p, before) == [], "a refused intent writes nothing"

    intent = p.ok("orchestrator", *publish_args(package, approval))["intent"]
    before = len(p.events())
    for role in AGENTS:
        for args in (("effect", "done-by-owner", intent, "--source", OWNER_SAYS, "--set", f"url={POST_URL}"),
                     ("effect", "done", intent, "--set", f"url={POST_URL}")):
            code, out = p.run(role, *args)
            assert code == 3, (role, args, out)
    assert kinds_since(p, before) == []
    assert [i["effect_id"] for i in p.ok("orchestrator", "effect", "open", "--factory", F)["open"]] == [intent]
