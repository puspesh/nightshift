"""S4 end to end: a plan approved on a card, from the packaged skill (card-plans, acceptance checks 7 and 8).

From the unpacked zip, on a project set up with ``/factory init`` (test_scenario.py) and a factory whose
type keeps its plans in project files and has them approved on a card (``plan_home.approved_by: card``),
the lead drafts a plan in ``factories/<factory>/plans/<slug>/`` and freezes it; the factory is hands-on,
so the plan needs the owner's approval (decision D2) and ``tasks from-plan`` refuses it until there is one.
The orchestrator numbers the lead's request, runs ``plan check`` when the owner answers on the card, and
only then writes the approval event; from-plan then creates the tasks.

A second run changes a frozen file while the card waits: ``plan check`` fails naming the file, the
orchestrator writes nothing, from-plan stays refused, and the fresh request with the current hashes is
what the owner approves. The writer of each step is checked, and the ledger kinds come in that order.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from e2e_support import CARD, CORE, SOURCE, Project, block, build_and_unpack, fm
from test_scenario import FACTORY, LEAD, init

SKILL = CORE / "skill" / "nightshift-core"
SLUG = "launch-note"
TYPE_NAME = "casework"

DESIGN = f"""---
plan: {SLUG}
version: 1
factory: dev
area: core
lead: {LEAD}
---

# Launch note

## Goal and why

Tell people what changed.
"""

WORK_PLAN = f"""---
plan: {SLUG}
version: 1
---

# Work plan: launch note (v1)

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Draft the note | build | nightshift-core/notes/launch.md | | the note names the change | S |
| T2 | Review the note | review | | T1 | the reviewer passes it | S |

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 3 | 2 | 6h |
"""


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


def card_type(p: Project) -> Path:
    """The packaged development type with its plans moved to project files and approved on a card."""
    tdir = p.tmp / "types" / TYPE_NAME
    shutil.copytree(p.skill / "types" / "development", tdir)
    text = (tdir / "type.yaml").read_text()
    merge_home = "plan_home:\n  where: repo\n  path: docs/plans/{slug}/\n  approved_by: merge\n"
    assert merge_home in text and "\nmode: hands-on\n" in text
    text = text.replace(merge_home, "plan_home:\n  where: project_files\n"
                                    "  path: factories/{factory}/plans/{slug}/\n  approved_by: card\n")
    (tdir / "type.yaml").write_text(text.replace("type: development\n", f"type: {TYPE_NAME}\n"))
    return tdir


@pytest.fixture
def running(tmp_path, skill):
    p = Project(tmp_path, skill)
    init(p)
    out = p.ok("orchestrator", "change", "propose", "--factory", "dev",
               body=fm({"command": f"/factory new {TYPE_NAME}", "short": "New card-plan factory",
                        "type_from": str(card_type(p)), "type_source": SOURCE},
                       block("factories/dev/factory.yaml", FACTORY)))
    p.validate(out["id"])
    p.approve_change(out)
    p.drive(out["id"], {LEAD: ("dev", "lead")})
    pinned = (p.root / "factories" / "dev" / "type" / "type.yaml").read_text()
    assert "approved_by: card" in pinned and "\nmode: hands-on\n" in pinned
    return p


# --------------------------------------------------------------------------
# helpers


def draft(p: Project) -> Path:
    """The lead drafts the plan in the factory's own plans folder."""
    d = p.root / "factories" / "dev" / "plans" / SLUG
    d.mkdir(parents=True)
    (d / "design.md").write_text(DESIGN)
    (d / "work-plan.md").write_text(WORK_PLAN)
    (d / "decisions.md").write_text("# Decisions\n\nNone yet.\n")
    return d


def plan_request(p: Project, role: str, hashes: list) -> str:
    return p.request(role, {"kind": "approval", "short": f"Approve plan {SLUG} v1", "for": "plan",
                            "plan": f"{SLUG}/v1", "hashes": hashes, "what": f"Start plan {SLUG} v1",
                            "evidence": [f"file:factories/dev/plans/{SLUG}/v1/design.md",
                                         f"file:factories/dev/plans/{SLUG}/v1/work-plan.md"],
                            "undo": "close the plan's tasks", "expires_at": "2027-01-06T10:00:00Z"}, "dev")


def check(p: Project, rid: str):
    return p.run("orchestrator", "plan", "check", "--factory", "dev", "--slug", SLUG, "--version", "1",
                 "--request", rid)


def approve(p: Project, role: str, rid: str, hashes: list):
    """The owner's card answer, recorded with the request's hashes (replies.md, step 4)."""
    return p.run(role, "ledger", "append", "approval", "--factory", "dev", "--source", CARD,
                 "--hash", hashes[-1]["hash"],
                 body=fm({"request": rid, "for": "plan", "approved_by": "owner", "hashes": hashes,
                          "option": "Approve"}))


def from_plan(p: Project, folder: Path):
    return p.run(LEAD, "tasks", "from-plan", "--factory", "dev", "--plan", str(folder / "v1" / "work-plan.md"),
                 "--slug", SLUG, "--version", "1", "--lead-number", "1")


def kinds_since(p: Project, count: int) -> list:
    return [(e["kind"], e["role"]) for e in p.events()[count:]]


# --------------------------------------------------------------------------
# A card plan from draft to tasks


def test_a_card_plan_is_frozen_approved_on_a_card_and_its_tasks_created(running):
    p = running
    folder = draft(p)
    before = len(p.events())

    # Only the factory's lead freezes it.
    for role in ("orchestrator", "steward"):
        code, out = p.run(role, "plan", "freeze", "--factory", "dev", "--slug", SLUG, "--lead-number", "1")
        assert code == 3, (role, out)
    assert not (folder / "v1").exists()
    frozen = p.ok(LEAD, "plan", "freeze", "--factory", "dev", "--slug", SLUG, "--lead-number", "1")
    assert frozen["plan"] == f"{SLUG}/v1"
    assert sorted(f.name for f in (folder / "v1").iterdir()) == ["decisions.md", "design.md", "work-plan.md"]
    hashes = frozen["hashes"]
    assert [h["effect"] for h in hashes] == ["design", "work-plan"]
    code, out = p.run(LEAD, "plan", "freeze", "--factory", "dev", "--slug", SLUG, "--lead-number", "1")
    assert code == 3 and "v1" in out["error"]["message"]  # a frozen version is never rewritten

    # Hands-on, so the plan needs the owner's approval: from-plan refuses it with none.
    code, out = from_plan(p, folder)
    assert code == 3, out
    assert any("hands-on" in r for r in out["approval_needed"]) and out["hashes"] == hashes
    assert not (p.root / "factories" / "dev" / "tasks").exists()

    # The lead asks with the printed hashes; the orchestrator numbers it and puts it on a card.
    rid = plan_request(p, LEAD, hashes)
    number = p.ask_owner(rid, hashes[-1]["hash"])
    assert re.fullmatch(r"R-\d+", number)

    # The owner answers on the card. The lead may not record it; the orchestrator checks first.
    code, out = approve(p, LEAD, rid, hashes)
    assert code == 3, out
    checked = p.ok("orchestrator", "plan", "check", "--factory", "dev", "--slug", SLUG, "--version", "1",
                   "--request", rid)
    assert checked["matches"] is True and checked["hashes"] == hashes
    code, out = approve(p, "orchestrator", rid, hashes)
    assert code == 0, out
    eid = out["id"]

    # Now from-plan creates the plan's tasks, citing the approval.
    made = p.ok(LEAD, "tasks", "from-plan", "--factory", "dev", "--plan", str(folder / "v1" / "work-plan.md"),
                "--slug", SLUG, "--version", "1", "--lead-number", "1")
    assert made["created"] == [f"{SLUG}/v1/T1", f"{SLUG}/v1/T2"] and made["approval"] == eid

    # The ledger: the orchestrator's asked event, then its approval; nothing from the refused steps.
    assert kinds_since(p, before) == [("asked", "orchestrator"), ("approval", "orchestrator")]


def test_a_frozen_file_changed_while_the_card_waits_voids_the_approval(running):
    p = running
    folder = draft(p)
    hashes = p.ok(LEAD, "plan", "freeze", "--factory", "dev", "--slug", SLUG, "--lead-number", "1")["hashes"]
    rid = plan_request(p, LEAD, hashes)
    p.ask_owner(rid, hashes[-1]["hash"])
    before = len(p.events())

    # A decision logged while the card waits doesn't void it: decisions.md isn't hashed.
    (folder / "v1" / "decisions.md").write_text("# Decisions\n\n## D1: a made-up minor choice\n")
    assert check(p, rid)[0] == 0

    # Someone edits the frozen design.md: plan check fails naming it, and the orchestrator writes nothing.
    (folder / "v1" / "design.md").write_text(DESIGN + "\nOne more line.\n")
    code, out = check(p, rid)
    assert code == 1 and out["matches"] is False
    assert [(c["file"], c["problem"]) for c in out["changed"]] == [("design.md", "changed since the request")]
    assert "design.md" in out["error"]["message"]
    fresh = out["hashes"]
    assert fresh[0]["hash"] != hashes[0]["hash"] and fresh[1] == hashes[1]
    assert kinds_since(p, before) == []

    # With no approval written, from-plan stays refused.
    code, out = from_plan(p, folder)
    assert code == 3 and "approval" in out["error"]["message"], out

    # The orchestrator asks again with a fresh request carrying the current hashes; the owner approves that.
    again = plan_request(p, "orchestrator", fresh)
    p.ask_owner(again, fresh[-1]["hash"])
    assert check(p, again)[0] == 0
    code, out = approve(p, "orchestrator", again, fresh)
    assert code == 0, out
    made = from_plan(p, folder)
    assert made[0] == 0 and made[1]["created"] == [f"{SLUG}/v1/T1", f"{SLUG}/v1/T2"], made
    assert kinds_since(p, before) == [("asked", "orchestrator"), ("approval", "orchestrator")]


def test_an_approval_of_other_hashes_is_refused(running):
    """A stale approval (hashes of an earlier freeze) never matches the frozen files now."""
    p = running
    folder = draft(p)
    hashes = p.ok(LEAD, "plan", "freeze", "--factory", "dev", "--slug", SLUG, "--lead-number", "1")["hashes"]
    rid = plan_request(p, LEAD, hashes)
    p.ask_owner(rid, hashes[-1]["hash"])
    assert approve(p, "orchestrator", rid, hashes)[0] == 0
    (folder / "v1" / "work-plan.md").write_text(WORK_PLAN.replace("Draft the note", "Draft two notes"))
    code, out = from_plan(p, folder)
    assert code == 3 and "no approval event matches" in out["error"]["message"], out
    assert not (p.root / "factories" / "dev" / "tasks").exists()
