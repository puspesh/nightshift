"""End-to-end dry run of the packaged skill (T15).

From the unpacked zip, in an empty working folder with no repo, a scratch
project runs:

1. ``/factory init`` and ``/factory new development`` with the real
   development type, for a public repo whose PRs go into a base branch that
   isn't its default branch (the way nightshift builds itself);
2. scenario 1: an owner request, a plan PR merged by the owner, two coders,
   one review round, two approved merges with their checks;
3. the steward's daily run, which reads that base branch, not the default one;
4. the change path on the running factory: a tightening at once, a loosening
   that waits for the owner.

After each part it checks the ledger events and status files the steps leave.
The code host is fake_gh.py behind the real adapter; ids of threads and cards
are made up, standing in for what only the platform can do.
"""

from __future__ import annotations

import collections

import pytest

from e2e_support import ADDRESS, BASE, CARD, SOURCE, Project, block, build_and_unpack, fm, fake_gh

PRINCIPLES = "# Principles\n\n| Id | Rule |\n|---|---|\n| P1 | Keep it simple. |\n| P6 | Evidence first. |\n"

NIGHTSHIFT = f"""skill: nightshift-core 0.1
time_zone: UTC
repos: [nightshift]
repo_settings:
  nightshift:
    address: {ADDRESS}
    visibility: public
services:
  code_host: github
  task_store: files
commit_author:
  name: Example Owner
  email: "1234567+example-owner@users.noreply.github.com"
threads_max: 6
incident_slots: 1
steward: "07:00"
models:
  default: opus
  reviewer: fable
factories: []
"""

FACTORY = f"""factory: dev
scope:
  nightshift: [nightshift-core/**]
areas:
  - name: core
    lead: dev-lead
    scope:
      nightshift: [nightshift-core/**]
tools:
  code:
    role: code_host
    options:
      base_branch:
        nightshift: {BASE}
  tasks:
    role: task_store
"""

WORK_PLAN = """# Work plan: pricing toggle (v1)

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Add the toggle | build | nightshift-core/app/toggle.py | | toggle test passes | S |
| T2 | Document the toggle | doc | nightshift-core/docs/toggle.md | | doc names the flag | S |
"""


@pytest.fixture(scope="module")
def skill(tmp_path_factory):
    return build_and_unpack(tmp_path_factory.mktemp("pkg"))[1]


@pytest.fixture
def p(tmp_path, skill):
    return Project(tmp_path, skill)


# --------------------------------------------------------------------------
# Part 1: init and a new development factory


def init(p: Project) -> None:
    (p.files / "principles.md").write_text(PRINCIPLES)
    out = p.ok("orchestrator", "init", body=fm({"short": "Set up nightshift"},
                                               block("nightshift.yaml", NIGHTSHIFT) + "\n"
                                               + block("principles.md", PRINCIPLES, "markdown")))
    assert out["class"] == "loosen"
    change = {"id": out["change"], "hash": out["hash"], "short": "Set up nightshift",
              "path": f"changes/{out['change']}.md"}
    p.validate(change["id"])
    code, err = p.run("orchestrator", "change", "apply", change["id"])
    assert code == 3 and "approval" in err["error"]["message"]
    p.approve_change(change)
    p.drive(change["id"], {"orchestrator": (None, None), "steward": (None, None)})


def new_factory(p: Project) -> dict:
    tdir = p.skill / "types" / "development"
    out = p.ok("orchestrator", "change", "propose", "--factory", "dev",
               body=fm({"command": "/factory new development", "short": "New dev factory",
                        "type_from": str(tdir)}, block("factories/dev/factory.yaml", FACTORY)))
    assert out["class"] == "loosen"
    p.validate(out["id"])
    p.approve_change({**out, "path": out["path"]})
    p.drive(out["id"], {"dev-lead": ("dev", "lead")})
    return out


@pytest.fixture
def running(p):
    init(p)
    new_factory(p)
    return p


def test_init_and_new_from_the_package(running):
    p = running
    text = (p.root / "factories/dev/type.lock.yaml").read_text()
    assert SOURCE["commit"] in text and SOURCE["repo"] in text  # pinned from SOURCE.yaml, no git needed
    assert p.ok("orchestrator", "config", "check-hash", "--all")["matches"] is True
    eff = p.ok("orchestrator", "config", "effective", "--factory", "dev")["effective"]
    assert eff["tools"]["code"]["options"]["base_branch"] == {"nightshift": BASE}
    agents = {a["role"]: a for a in p.json("status/agents.json")["agents"]}
    assert {"orchestrator", "steward", "dev-lead"} <= set(agents)
    kinds = collections.Counter(e["kind"] for e in p.events())
    assert kinds["change"] == 2 and kinds["approval"] == 2 and kinds["asked"] >= 2
    assert (p.root / "factories/dev/POLICY.md").is_file()
    assert "Moved to nightshift/principles.md" in (p.files / "principles.md").read_text()


# --------------------------------------------------------------------------
# Part 2: scenario 1 (plan PR, two coders, one review round, two merges)

LEAD = "dev-lead"


def code(p, role, *args):
    return p.ok(role, "code", *args, "--factory", "dev")


def hash_of(p, text: str) -> str:
    f = p.body(text)
    return p.ok("orchestrator", "hash", f)["hash"]


def open_branch_pr(p, role, branch, title, files_msg, trailers=True):
    """An agent makes a branch from the base, pushes one commit, and opens a PR into the base."""
    code(p, role, "create-branch", "--repo", ADDRESS, "--name", branch, "--from", BASE)
    msg = files_msg + (f"\n\nNightshift-Run: {role}-run\nNightshift-Role: {role}" if trailers else "")
    p.gh_do(fake_gh.push, ADDRESS, branch, msg)
    body = p.body(f"{title}\n")
    pr = code(p, role, "open-pr", "--repo", ADDRESS, "--branch", branch, "--base", BASE, "--title", title,
              "--body-file", body)
    assert p.gh()["repos"][ADDRESS]["prs"][str(pr["number"])]["base"] == BASE
    return pr


def scenario_one(p: Project) -> dict:
    out = {}
    # The owner asks for work; the orchestrator routes it to the one factory whose intake takes it.
    eff = p.ok("orchestrator", "config", "effective", "--factory", "dev")["effective"]
    entry = next(e for e in eff["intake"] if e["kind"] == "change-request")
    fields = {"what": "Add a pricing toggle", "why": "made-up ask", "done-when": "the toggle ships"}
    assert all(f in fields for f in entry["needs"])
    p.ok("orchestrator", "record", "write", "intake", "--factory", "dev", body=fm({
        "kind": "request", "intake_kind": "change-request", "source": "message:cmsg_01OwnerAsks",
        "trust": "trusted", "fields": fields, "filed_by": "orchestrator", "received_at": "2026-12-30T10:00:00Z"}))

    # The lead reads its base branch from the effective rules and opens a plan PR into it.
    base = eff["tools"]["code"]["options"]["base_branch"]["nightshift"]
    assert base == BASE
    plan_pr = open_branch_pr(p, LEAD, "plan/pricing-toggle-v1", "Plan: pricing toggle v1", "Plan v1")
    plan_req = p.request(LEAD, {"kind": "todo", "short": "Merge plan PR", "for": "plan",
                                "what": f"Merge plan PR {plan_pr['number']}",
                                "evidence": [f"pr:{plan_pr['number']}", plan_pr["url"]],
                                "useful_until": "2027-01-06T10:00:00Z"}, "dev")
    plan_hash = hash_of(p, WORK_PLAN)
    out["plan_number"] = p.ask_owner(plan_req, plan_hash)
    p.ok("orchestrator", "status", "rebuild")
    assert plan_req in str(p.json("status/waiting.json")["items"])  # waits on the owner

    # The owner merges the plan PR on the code host; the lead sees it with pr-state (public repo: no watching).
    merge_sha = p.gh_do(fake_gh.owner_merge, ADDRESS, plan_pr["number"])
    st = code(p, LEAD, "pr-state", "--repo", ADDRESS, "--pr", plan_pr["number"])
    assert st["merged"] and st["merge_sha"] == merge_sha and st["base"] == BASE
    p.owner_approves(plan_req, "plan", plan_hash, source=f"pr:{plan_pr['number']}@{merge_sha}", factory="dev")

    # Tasks come from the plan, and the lead opens its run record.
    plan_file = p.body(WORK_PLAN)
    made = p.ok(LEAD, "tasks", "from-plan", "--factory", "dev", "--plan", plan_file, "--slug", "pricing-toggle",
                "--version", "1", "--lead-number", "1")
    assert sorted(made["created"]) == ["pricing-toggle/v1/T1", "pricing-toggle/v1/T2"]
    run = p.ok(LEAD, "record", "write", "run-record", "--factory", "dev", "--lead-number", "1", body=fm({
        "factory": "dev", "policy_hash": p.ok("orchestrator", "policy", "render", "--factory", "dev")["policy_hash"],
        "trigger": "message:cmsg_01OwnerAsks", "timeline": [], "decisions": [], "ledger_events": [],
        "lessons": [], "result": None}))["id"]

    # Two coders and a reviewer on another model, asked for with one brief each.
    briefs = []
    for role, kind, task, model in (("coder-1", "worker", "pricing-toggle/v1/T1", "opus"),
                                    ("coder-2", "worker", "pricing-toggle/v1/T2", "opus"),
                                    ("code-reviewer", "reviewer", "pricing-toggle/v1/T1", "fable")):
        brief = fm({"agent_role": role, "kind": kind, "factory": "dev", "task": task, "plan": "pricing-toggle/v1",
                    "done_when": ["the task's checks pass"], "touches": ["nightshift-core/app/**"],
                    "deadline": "2026-12-30T18:00:00Z", "tools": ["code"], "principles": ["P1", "P6"],
                    "announcements": [], "report_to": LEAD, "model": model})
        p.ok(LEAD, "record", "check-brief", body=brief)
        briefs.append((role, kind, model))
    p.request(LEAD, {"kind": "ask-orchestrator", "short": "Start 2 coders, 1 reviewer",
                     "question": "Start coder-1, coder-2 and code-reviewer with the attached briefs"}, "dev")
    for role, kind, model in briefs:
        p.ok("orchestrator", "agents", "set", role, "--thread", f"cmsg_01Example{role.replace('-', '')}",
             "--model", model, "--factory", "dev", "--kind", kind)
    models = {a["role"]: a["model"] for a in p.json("status/agents.json")["agents"]}
    assert models["code-reviewer"] != models["coder-1"]  # P9

    # Each coder builds on its own branch and opens a PR into the base branch.
    prs = []
    for role, task, branch in (("coder-1", "T1", "task/pricing-toggle-t1"), ("coder-2", "T2", "task/pricing-toggle-t2")):
        p.ok(LEAD, "tasks", "update", f"pricing-toggle/v1/{task}", "--stage", "build", "--lead-number", "1")
        pr = open_branch_pr(p, role, branch, f"{task}: pricing toggle", f"{task} work")
        p.ok(LEAD, "tasks", "update", f"pricing-toggle/v1/{task}", "--stage", "review", "--lead-number", "1")
        prs.append(pr)

    # One review round passes on each PR's head; the lead checks the head didn't move, then asks for the merge.
    approvals = []
    for pr in prs:
        head = code(p, LEAD, "pr-state", "--repo", ADDRESS, "--pr", pr["number"])["head_sha"]
        assert head == pr["head_sha"]
        p.ok(LEAD, "record", "append", "run-record", run, "--lead-number", "1", "--set",
             f'timeline=[{{"at": "2026-12-30T11:00:00Z", "what": "review round 1 passed PR {pr["number"]} at {head}"}}]')
        content = hash_of(p, head)
        rid = p.request(LEAD, {"kind": "approval", "short": f"Merge PR {pr['number']}", "for": "merge",
                               "what": f"Merge PR {pr['number']} at {head}", "hash": content,
                               "effect_type": "merge_code_pr", "evidence": [f"pr:{pr['number']}", pr["url"]],
                               "undo": "a revert PR", "expires_at": "2027-01-06T10:00:00Z"}, "dev")
        p.ask_owner(rid, content)
        approvals.append((pr, head, content, p.owner_approves(rid, "merge", content, factory="dev")))

    # The lead merges each under its approval; the reviewer checks the effect.
    for pr, head, content, approval in approvals:
        intent = p.ok(LEAD, "effect", "intent", "merge_code_pr", "--factory", "dev",
                      "--key", f"repo={ADDRESS},pr={pr['number']},head_commit={head}",
                      "--content-hash", content, "--approval", approval)["intent"]
        merged = code(p, LEAD, "merge", "--repo", ADDRESS, "--pr", pr["number"], "--expected-head", head,
                      "--intent", intent)
        done = p.ok(LEAD, "effect", "done", intent, "--set", f"merge_sha={merged['merge_sha']}",
                    "--set", f"content_hash={content}", "--set", f"url={merged['url']}")
        assert done["content_matches"] is True
        check = code(p, LEAD, "merge-check", "--repo", ADDRESS, "--pr", pr["number"], "--reviewed", head)
        assert check["matches"] is True
        p.ok("code-reviewer", "effect", "check", intent, "--result", "verified",
             "--set", f"merge_sha={merged['merge_sha']}", "--set", "merged_head_is_reviewed=true")

    for task in ("T1", "T2"):
        p.ok(LEAD, "tasks", "close", f"pricing-toggle/v1/{task}", "--reason", "done", "--lead-number", "1")
    p.ok(LEAD, "record", "append", "run-record", run, "--lead-number", "1", "--set", "result=done")
    p.ok("orchestrator", "status", "rebuild")
    out.update(run=run, prs=prs)
    return out


def test_scenario_one_into_a_base_branch(running):
    p = running
    out = scenario_one(p)
    repo = p.gh()["repos"][ADDRESS]
    # Every merge landed on the base branch, none on the default branch.
    assert repo["branches"]["main"] == next(s for s, c in repo["commits"].items() if not c["parents"])
    base_line = fake_gh._ancestors(repo, repo["branches"][BASE])
    assert sum(len(repo["commits"][s]["parents"]) == 2 for s in base_line) == 3
    # Nothing is left open or waiting.
    left = p.ok("orchestrator", "effect", "open", "--factory", "dev")
    assert (left["open"], left["unchecked"], left["due"]) == ([], [], [])
    waiting = p.json("status/waiting.json")
    assert waiting["items"] == []
    tasks = p.ok(LEAD, "tasks", "list", "--factory", "dev")["tasks"]
    assert {t["id"]: t["stage"] for t in tasks} == {"pricing-toggle/v1/T1": "done", "pricing-toggle/v1/T2": "done"}
    # The ledger holds every step, in kinds and counts.
    kinds = collections.Counter(e["kind"] for e in p.events())
    assert kinds["approval"] == 2 + 3  # init, new; the plan merge and two merges
    assert kinds["intent"] == 2 and kinds["done"] == 2 and kinds["verified"] == 2
    assert kinds["change"] == 2 and kinds["failed"] == 0
    plan = [e for e in p.events("approval") if e.get("factory") == "dev"]
    assert len(plan) == 3
    # Every record written on the way passes its template.
    paths = [str(x) for x in p.root.rglob("*.md") if "/ledger/" not in str(x) and "/type/" not in str(x)
             and x.name not in ("POLICY.md", "principles.md", "INDEX.md")]
    assert p.ok("orchestrator", "record", "check", *paths)["findings"] == []


# --------------------------------------------------------------------------
# Part 3: the steward follows the base branch


def test_steward_reads_the_base_branch_at_its_address(running):
    p = running
    scenario_one(p)
    p.gh_do(lambda s: s.update(calls=[]))
    p.ok("steward", "steward", "run")
    report = p.json("steward/latest.json")
    entry = next(c for c in report["checks"] if c["check"] == "commits")
    assert entry["result"] == "pass" and BASE in entry["detail"], entry
    approvals = next(c for c in report["checks"] if c["check"] == "approvals")
    assert approvals["result"] == "pass", approvals  # the plan's pr: source, read at the repo's address
    logs = [c for c in p.gh()["calls"] if "/commits?" in c[1]]
    assert logs and all(c[1].startswith(f"repos/{ADDRESS}/commits?") and f"sha={BASE}" in c[1] for c in logs)
    assert [f for f in report.get("flags", []) if f["check"] == "commits"] == []

    # An agent commit pushed straight to the base branch is flagged; one on the default branch isn't read.
    p.gh_do(fake_gh.push, ADDRESS, "main", "unrelated\n\nNightshift-Run: coder-9-run\nNightshift-Role: coder-9")
    code, clean = p.run("steward", "steward", "check", "--only", "commits")
    assert code == 0, clean
    p.gh_do(fake_gh.push, ADDRESS, BASE, "sneaky\n\nNightshift-Run: coder-9-run\nNightshift-Role: coder-9")
    code, flagged = p.run("steward", "steward", "check", "--only", "commits")
    assert code == 1
    assert [f["what"] for f in flagged["flags"]] == [f"agent commit pushed straight to nightshift's {BASE} branch"]


# --------------------------------------------------------------------------
# Part 4: the change path on the running factory


def test_tightening_applies_at_once_and_loosening_waits(running):
    p = running
    tight = p.ok("orchestrator", "change", "propose", "--factory", "dev", body=fm(
        {"command": "/factory dev lower asks to 3", "short": "Dev asks 5 to 3"},
        block("factories/dev/factory.yaml", FACTORY + "asks_per_day: 3\n")))
    assert tight["class"] == "tighten"
    p.validate(tight["id"])
    p.drive(tight["id"], {})
    loose = p.ok("orchestrator", "change", "propose", "--factory", "dev", body=fm(
        {"command": "/factory dev raise asks to 9", "short": "Dev asks 3 to 9"},
        block("factories/dev/factory.yaml", FACTORY + "asks_per_day: 9\n")))
    assert loose["class"] == "loosen"
    p.validate(loose["id"])
    code, err = p.run("orchestrator", "change", "apply", loose["id"])
    assert code == 3 and loose["hash"] in err["error"]["message"]
    assert "asks_per_day: 3" in (p.root / "factories/dev/factory.yaml").read_text()
    p.approve_change(loose, factory="dev")
    p.drive(loose["id"], {})
    assert "asks_per_day: 9" in (p.root / "factories/dev/factory.yaml").read_text()
    assert p.ok("orchestrator", "config", "check-hash", "--all")["matches"] is True
    kinds = collections.Counter(e["kind"] for e in p.events())
    assert kinds["change"] == 4 and kinds["approval"] == 3  # the tightening needed none
