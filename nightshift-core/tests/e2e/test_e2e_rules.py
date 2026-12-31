"""S7 end to end: plans approved under a standing approval rule, from the packaged skill (approval-rules,
acceptance check 8).

From the unpacked zip, on a project set up with ``/factory init`` (test_scenario.py) and a factory whose plans
are approved on a card (test_card_plans.py), the owner adds rule AR-1 through an approved change, and
``change apply`` puts it in force. The lead freezes a small plan, two reviewers on other models write their
own ``review`` events, and the orchestrator runs ``plan check`` and ``rule check``: both pass, so it approves
the plan under AR-1 with every condition, and ``tasks from-plan`` creates its tasks with no card. The second
approval is the rule's sample: the steward flags it until the orchestrator raises the owner's review
request. A merge of the first plan fails its check; the steward finds the bad outcome, the orchestrator
suspends the rule, and the next plan's rule check exits 3, so that plan goes to the owner on a card. A
second test revokes the rule on the owner's word. Every value is made up.
"""

from __future__ import annotations

import sys

import pytest

from e2e_support import ADDRESS, CARD, CORE, Project, block, build_and_unpack, fm
from test_card_plans import SOURCE, card_type
from test_scenario import FACTORY, LEAD, hash_of, init, open_branch_pr

OWNER_SAYS = "message:cmsg_01OwnerRevokes"
REVIEWERS = {"reviewer-1": "sonnet", "reviewer-2": "fable"}  # the lead runs on opus
ENVELOPE = ("envelope:\n  threads_at_once: 2\n  threads_per_day: 6\n  review_rounds: 2\n  deadline: 3d\n"
            "  largest_plan: M\n")

RULE = {"id": "AR-1", "short": "Small notes", "covers": "Small plans that write one note", "factories": ["dev"],
        "when": [{"kind": "max_size", "value": "S"}, {"kind": "touches_only", "value": ["nightshift-core/notes/**"]},
                 {"kind": "no_new_effect_types", "value": True}, {"kind": "inside_envelope", "value": True},
                 {"kind": "trusted_input", "value": True}],
        "reviewer": "fresh_different_model", "sample": 2, "expires": "2027-03-31", "status": "active"}

CONDITIONS = ["max_size", "touches_only", "no_new_effect_types", "inside_envelope", "trusted_input", "reviewer",
              "plan_only", "no_product_decision", "no_policy_change"]


def design(slug: str) -> str:
    return (f"---\nplan: {slug}\nversion: 1\nfactory: dev\narea: core\nlead: {LEAD}\n---\n\n# {slug}\n\n"
            "## Goal and why\n\nTell people what changed.\n\n## Effects\n\nNo outside effect.\n\n"
            "## Open decisions\n\nNone.\n")


def work_plan(slug: str) -> str:
    return (f"---\nplan: {slug}\nversion: 1\n---\n\n# Work plan: {slug} (v1)\n\n## Tasks\n\n"
            "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n"
            f"| T1 | Draft the note | build | nightshift-core/notes/{slug}.md | | the note names the change | S |\n\n"
            "## Envelope\n\n| threads_at_once | threads_in_total | review_rounds | deadline |\n|---|---|---|---|\n"
            "| 1 | 2 | 2 | 1d |\n")


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


@pytest.fixture
def running(tmp_path, skill):
    """A card-plan factory with an envelope, its lead, and two reviewers on models other than the lead's."""
    p = Project(tmp_path, skill)
    init(p)
    out = p.ok("orchestrator", "change", "propose", "--factory", "dev",
               body=fm({"command": "/factory new casework", "short": "New card-plan factory",
                        "type_from": str(card_type(p)), "type_source": SOURCE},
                       block("factories/dev/factory.yaml", FACTORY + ENVELOPE)))
    p.validate(out["id"])
    p.approve_change(out)
    p.drive(out["id"], {LEAD: ("dev", "lead")})
    for role, model in REVIEWERS.items():
        p.ok("orchestrator", "agents", "set", role, "--thread", f"cmsg_01Example{role.replace('-', '')}",
             "--model", model, "--factory", "dev", "--kind", "reviewer")
    return p


# --------------------------------------------------------------------------
# helpers


def events(p: Project, kind: str) -> list:
    """The ledger's events of a kind, oldest first, each read whole from its file."""
    scripts = str(CORE / "skill" / "nightshift-core" / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from nslib import records
    return [{**records.read(p.root / e["path"])[0], "id": e["id"]} for e in p.events(kind)]


def add_rule(p: Project) -> dict:
    """The owner approves a change that carries rules/AR-1.md; applying it writes the rule's `added` event."""
    text = fm({"skill": "0.1.0", "written_at": "2026-12-30T10:00:00Z", "role": "orchestrator", **RULE})
    out = p.ok("orchestrator", "change", "propose", "--project",
               body=fm({"command": "/factory rules add", "short": "Add AR-1"}, block("rules/AR-1.md", text)))
    assert out["class"] == "loosen", out  # a rule is the owner's
    p.validate(out["id"])
    p.approve_change(out)
    p.drive(out["id"], {})
    return out


def frozen_plan(p: Project, slug: str) -> tuple[str, list]:
    """The lead, run on the owner's trusted intake item, drafts and freezes a plan; both reviewers pass it at its hash,
    and the lead asks for its approval. Returns the request, the plan's hashes and the lead's run record."""
    intake = p.ok("orchestrator", "record", "write", "intake", "--factory", "dev", body=fm({
        "kind": "request", "intake_kind": "change-request", "source": "message:cmsg_01OwnerAsks",
        "trust": "trusted", "fields": {"what": f"Write {slug}", "why": "made-up ask", "done-when": "it is written"},
        "filed_by": "orchestrator", "received_at": "2026-12-30T10:00:00Z"}))["id"]
    run = p.ok(LEAD, "record", "write", "run-record", "--factory", "dev", "--lead-number", "1", body=fm({
        "factory": "dev", "policy_hash": p.ok("orchestrator", "policy", "render", "--factory", "dev")["policy_hash"],
        "trigger": {"kind": "request", "at": "2026-12-30T10:00:00Z", "intake": intake}, "plan": f"{slug}/v1", "timeline": [], "decisions": [],
        "ledger_events": [], "lessons": [], "result": None}))["id"]
    d = p.root / "factories" / "dev" / "plans" / slug
    d.mkdir(parents=True)
    (d / "design.md").write_text(design(slug))
    (d / "work-plan.md").write_text(work_plan(slug))
    (d / "decisions.md").write_text("# Decisions\n\nNone yet.\n")
    hashes = p.ok(LEAD, "plan", "freeze", "--factory", "dev", "--slug", slug, "--lead-number", "1")["hashes"]
    tree = p.ok(LEAD, "hash", "--tree", str(d / "v1"))["hash"]
    for role in REVIEWERS:
        p.ok(role, "ledger", "append", "review", "--factory", "dev", "--hash", tree,
             "--set", f"plan={slug}/v1", "--set", "result=pass")
    rid = p.request(LEAD, {"kind": "approval", "short": f"Approve plan {slug} v1", "for": "plan",
                           "plan": f"{slug}/v1", "hashes": hashes, "what": f"Start plan {slug} v1",
                           "evidence": [f"file:factories/dev/plans/{slug}/v1/design.md"],
                           "undo": "close the plan's tasks", "expires_at": "2027-01-06T10:00:00Z"}, "dev")
    return rid, hashes, run


def plan_check(p: Project, slug: str, rid: str) -> dict:
    return p.ok("orchestrator", "plan", "check", "--factory", "dev", "--slug", slug, "--version", "1",
                "--request", rid)


def approve_under_rule(p: Project, slug: str, rid: str, hashes: list) -> dict:
    """roles/orchestrator.md, "Approving under a rule": plan check, rule check, then the approval."""
    assert plan_check(p, slug, rid)["matches"] is True
    checked = p.ok("orchestrator", "rule", "check", "--rule", "AR-1", "--request", rid)
    assert checked["passed"] is True
    assert [c["name"] for c in checked["conditions"]] == CONDITIONS
    assert {c["result"] for c in checked["conditions"]} == {"pass"}
    eid = p.ok("orchestrator", "ledger", "append", "approval", "--factory", "dev", "--source", "file:rules/AR-1.md",
               "--hash", hashes[-1]["hash"],
               body=fm({"request": rid, "for": "plan", "approved_by": "AR-1", "hashes": hashes,
                        "conditions": checked["conditions"]}))["id"]
    return next(e for e in events(p, "approval") if e["id"] == eid)


def from_plan(p: Project, slug: str):
    folder = p.root / "factories" / "dev" / "plans" / slug / "v1"
    return p.run(LEAD, "tasks", "from-plan", "--factory", "dev", "--plan", str(folder / "work-plan.md"),
                 "--slug", slug, "--version", "1", "--lead-number", "1")


def rules_flags(p: Project) -> list:
    out = p.run("steward", "steward", "check", "--only", "rules")[1]
    return [f["what"] for f in out["flags"] if f["check"] == "rules"]


def owner_card(p: Project, slug: str, rid: str, hashes: list) -> str:
    """The plan goes to the owner: numbered, on a card, plan check first, then the owner's approval."""
    p.ask_owner(rid, hashes[-1]["hash"])
    assert plan_check(p, slug, rid)["matches"] is True
    return p.ok("orchestrator", "ledger", "append", "approval", "--factory", "dev", "--source", CARD,
                "--hash", hashes[-1]["hash"],
                body=fm({"request": rid, "for": "plan", "approved_by": "owner", "hashes": hashes,
                         "option": "Approve"}))["id"]


def failed_merge(p: Project, slug: str, run: str) -> str:
    """The plan's task is merged under the owner's approval, and its effect check fails; the lead's run record
    for the plan names the effect."""
    pr = open_branch_pr(p, LEAD, f"task/{slug}-t1", f"{slug} T1", f"{slug} T1 work")
    n, head = pr["number"], pr["head_sha"]
    content = hash_of(p, head)
    rid = p.request(LEAD, {"kind": "approval", "short": f"Merge PR {n}", "for": "merge", "what": f"Merge PR {n}",
                           "hash": content, "effect_type": "merge_code_pr", "evidence": [f"pr:{n}"],
                           "undo": "a revert PR", "expires_at": "2027-01-06T10:00:00Z"}, "dev")
    p.ask_owner(rid, content)
    approval = p.owner_approves(rid, "merge", content, factory="dev")
    intent = p.ok(LEAD, "effect", "intent", "merge_code_pr", "--factory", "dev",
                  "--key", f"repo={ADDRESS},pr={n},head_commit={head}", "--content-hash", content,
                  "--approval", approval)["intent"]
    p.ok(LEAD, "record", "append", "run-record", run, "--lead-number", "1", "--set", f'ledger_events=["{intent}"]')
    p.ok(LEAD, "effect", "done", intent, "--set", f'merge_sha="{head}"')
    p.ok("reviewer-1", "effect", "check", intent, "--result", "failed", "--set", "note=the note names no change")
    return next(e["id"] for e in events(p, "failed") if e["effect_id"] == intent)


# --------------------------------------------------------------------------
# a rule from its change to its suspension


def test_a_rule_approves_samples_and_is_suspended_on_a_failed_check(running):
    p = running

    # The rule comes into force only through the owner's approved change.
    change = add_rule(p)
    [added] = events(p, "rule")
    assert (added["rule"], added["action"], added["change"], added["role"]) == ("AR-1", "added", change["id"],
                                                                               "orchestrator")

    # The first plan passes plan check and rule check, so the orchestrator approves it under AR-1, no card.
    rid, hashes, run = frozen_plan(p, "note-one")
    first = approve_under_rule(p, "note-one", rid, hashes)
    assert (first["approved_by"], first["for"], first["sampled"]) == ("AR-1", "plan", False)
    assert [c["name"] for c in first["conditions"]] == CONDITIONS
    assert first["source"] == {"kind": "file", "id": "rules/AR-1.md"}
    assert not [e for e in events(p, "asked") if e.get("request") == rid]  # nothing was put to the owner
    code, made = from_plan(p, "note-one")
    assert code == 0 and made["created"] == ["note-one/v1/T1"] and made["approval"] == first["id"], made
    assert rules_flags(p) == []

    # The second is the rule's sample (every 2nd): the steward flags it until the owner's request is raised.
    rid2, hashes2, _ = frozen_plan(p, "note-two")
    second = approve_under_rule(p, "note-two", rid2, hashes2)
    assert second["sampled"] is True
    assert any("sampled approval" in w and second["id"] in w for w in rules_flags(p))
    review = p.request("orchestrator", {"kind": "fyi", "short": "Approved under AR-1, for your review",
                                        "question": "Plan note-two v1 was approved under AR-1; reject it to overturn",
                                        "evidence": [second["id"]]}, "dev")
    p.ask_owner(review, hash_of(p, (p.root / "requests" / f"{review}.md").read_text()))
    assert rules_flags(p) == []

    # A merge of the first plan fails its check: a bad outcome. The steward finds it; the orchestrator suspends.
    failed = failed_merge(p, "note-one", run)
    flags = rules_flags(p)
    assert len(flags) == 1 and "still active after a bad outcome on plan note-one/v1" in flags[0], flags
    assert failed in flags[0]
    out = p.ok("orchestrator", "rule", "suspend", "--rule", "AR-1", "--reason", "a failed check on note-one",
               "--source", f"ledger:{failed}")
    assert [(e["action"], e.get("reason")) for e in events(p, "rule")][-1] == ("suspended", "a failed check on note-one")
    assert out["event"] == events(p, "rule")[-1]["id"]
    assert rules_flags(p) == []

    # The next plan's rule check now exits 3, so the plan goes to the owner on a card, and only then starts.
    rid3, hashes3, _ = frozen_plan(p, "note-three")
    code, out = p.run("orchestrator", "rule", "check", "--rule", "AR-1", "--request", rid3)
    assert code == 3, out
    code, out = from_plan(p, "note-three")
    assert code == 3, out
    owners = owner_card(p, "note-three", rid3, hashes3)
    code, made = from_plan(p, "note-three")
    assert code == 0 and made["approval"] == owners, made

    # Under the suspended rule, an approval is refused even with conditions that once passed.
    code, out = p.run("orchestrator", "ledger", "append", "approval", "--factory", "dev",
                      "--source", "file:rules/AR-1.md", "--hash", hashes3[-1]["hash"],
                      body=fm({"request": rid3, "for": "plan", "approved_by": "AR-1", "hashes": hashes3,
                               "conditions": first["conditions"]}))
    assert code == 3, out
    assert [e["approved_by"] for e in events(p, "approval") if e.get("for") == "plan"] == ["AR-1", "AR-1", "owner"]


def test_the_owners_revoke_applies_at_once(running):
    p = running
    add_rule(p)
    rid, hashes, run = frozen_plan(p, "note-one")
    assert p.ok("orchestrator", "rule", "check", "--rule", "AR-1", "--request", rid)["passed"] is True

    # Only the orchestrator records it, and only from the owner's own card or message.
    code, out = p.run(LEAD, "rule", "revoke", "--rule", "AR-1", "--source", OWNER_SAYS, "--reason", "not needed")
    assert code == 3, out
    code, out = p.run("orchestrator", "rule", "revoke", "--rule", "AR-1", "--source", "file:rules/AR-1.md",
                      "--reason", "not needed")
    assert code == 3, out
    out = p.ok("orchestrator", "rule", "revoke", "--rule", "AR-1", "--source", OWNER_SAYS, "--reason", "not needed")
    ev = events(p, "rule")[-1]
    assert (ev["action"], ev["source"], ev["factory"], ev["id"]) == (
        "revoked", {"kind": "message", "id": "cmsg_01OwnerRevokes"}, None, out["event"])
    assert "status: revoked" in (p.root / "rules" / "AR-1.md").read_text()

    # At once: the same plan's rule check now exits 3, and the plan goes to the owner.
    code, out = p.run("orchestrator", "rule", "check", "--rule", "AR-1", "--request", rid)
    assert code == 3, out
    code, out = p.run("orchestrator", "rule", "revoke", "--rule", "AR-1", "--source", OWNER_SAYS,
                      "--reason", "again")
    assert code == 3, out  # already revoked
    owners = owner_card(p, "note-one", rid, hashes)
    code, made = from_plan(p, "note-one")
    assert code == 0 and made["approval"] == owners, made
