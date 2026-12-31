"""T16: the genericity check, as far as it can be run.

The real content type (types/content/, with a made-up factory file) and the
website sketch (types/_sketches/website.yaml) are laid out as one made-up
project next to the real development type, and the core runs on it: the
validator, POLICY.md, setup to-dos, the task store, the effect steps, status
and the steward. Each test walks one of the scenarios docs/genericity-check.md
names. A test marked xfail shows a gap listed there, with its number; when the
gap is fixed the mark goes.
"""
import json

import pytest

import sketch_support as S

yaml = pytest.importorskip("yaml")
jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

BASE = "https://schemas.nightshift.invalid/"
HASH = "a" * 64
POST_URL = "https://social.example/acme/posts/1"


def schema_validator(ref):
    schemas = [json.loads(p.read_text()) for p in sorted((S.CORE / "schemas").rglob("*.json"))]
    schemas.append(json.loads((S.CORE / "registry" / "effect.schema.json").read_text()))
    reg = referencing.Registry().with_resources(
        (s["$id"], referencing.Resource.from_contents(s)) for s in schemas if "$id" in s)
    return jsonschema.Draft202012Validator({"$ref": ref}, registry=reg)


@pytest.fixture
def project(ns_root):
    root = S.build_project(ns_root)
    S.ok(root, "orchestrator", "agents", "set", "orchestrator", "--thread", "cmsg_01ExampleOrch", "--model", "opus")
    for role, factory, kind, model in [
        ("dev-lead", "dev", "lead", "opus"),
        ("content-lead", "content", "lead", "opus"),
        ("post-checker", "content", "reviewer", "fable"),
        ("website-lead", "website", "lead", "opus"),
    ]:
        S.ok(root, "orchestrator", "agents", "set", role, "--thread", "cmsg_01Example" + role.replace("-", ""),
             "--model", model, "--factory", factory, "--kind", kind)
    return root


# --- the sketches against the final schemas ---------------------------------------


@pytest.mark.parametrize("name", ["content", "website"])
def test_sketch_matches_the_schemas(name):
    s = S.sketch(name)
    schema_validator(BASE + "schemas/config/factory-type.schema.json").validate(s["type"])
    schema_validator(BASE + "registry/effect.schema.json#/$defs/type_registry").validate(s["registry"])
    schema_validator(BASE + "schemas/config/factory.schema.json").validate(s["factory"])


def test_sketches_bring_their_own_effect_types():
    core = {p.stem for p in (S.CORE / "registry" / "effects").glob("*.yaml")}
    for name in ("content", "website"):
        own = set(S.sketch(name)["registry"])
        assert own and not own & core, "a new kind of work needs no change to the core registry"


def test_content_type_has_no_repo_and_no_code_host():
    t = S.sketch("content")["type"]
    assert "code_host" not in t["services"]["required"] + t["services"]["optional"]
    assert t["plan_home"]["where"] == "project_files"
    # The real type reaches its calendar through the calendar service role, which the sketch didn't have.
    assert all("connector" in tool or tool.get("role") in ("task_store", "calendar") for tool in t["tools"].values())


def test_the_content_sketch_is_gone_and_the_website_sketch_stays():
    assert not (S.SKETCHES / "content.yaml").exists()
    assert (S.SKETCHES / "website.yaml").exists()


def test_the_content_factory_is_the_real_type(project):
    pinned = project / "factories" / "content" / "type"
    assert sorted(p.relative_to(pinned) for p in pinned.rglob("*") if p.is_file()) == \
        sorted(p.relative_to(S.CONTENT_TYPE) for p in S.CONTENT_TYPE.rglob("*") if p.is_file())
    assert S.sketch("content")["principles"] == ["C1", "C2", "C3", "C4", "C5"]


def test_three_factories_validate_together(project):
    out = S.ok(project, "validator", "config", "validate", "--all")
    assert out["findings"] == []
    # The host routes are reserved until S15: present in the relay block, told as not built, never refused.
    notes = {(n["path"], n["message"].split("'")[1]) for n in out["notes"]}
    assert notes == {("factories/website/tools.host", r) for r in ("rollback", "status", "deploys", "logs")} | {
        ("factories/website/agents.preview-reviewer.tools", "status")}
    assert all("not built" in n["message"] for n in out["notes"])


# --- scenario walks ---------------------------------------------------------------


def publish_request(root, role="content-lead"):
    req = S.record_file(root, "publish.md", {
        "short": "Publish the launch post", "kind": "approval", "factory": "content",
        "what": "Publish the launch post package", "why": "Launch day", "urgency": "today",
        "deadline": None, "safe_default": "not published", "blocks": [], "for": "effect", "hash": HASH,
        "evidence": ["drive:Content/launch/post.md"], "effect_type": "publish_post",
        "undo": "Delete the post", "expires_at": "2027-01-06T10:00:00Z", "plan": "launch-post/v1"})
    return S.ok(root, role, "record", "write", "request", "--factory", "content", "--from", req)["id"]


def approve(root, rid):
    S.ok(root, "orchestrator", "number", "give", "R", "--for", rid, "--hash", HASH)
    return S.ok(root, "orchestrator", "ledger", "append", "approval", "--factory", "content",
                "--source", "card:decision-1", "--hash", HASH, "--set", f"request={rid}",
                "--set", "for=effect", "--set", "approved_by=owner", "--set", "option=Approve")["id"]


def test_a_post_published_by_hand_goes_through_the_same_effect_steps(project):
    """No adapter, no repo: approval, intent, the owner's own step, a check by another role."""
    approval = approve(project, publish_request(project))
    key = f"post_id=launch,package_hash={HASH}"
    intent_args = ["effect", "intent", "publish_post", "--factory", "content", "--key", key,
                   "--content-hash", HASH, "--approval", approval]
    code, out = S.run(project, "content-lead", *intent_args)
    assert code == 3, "an owner-only step is never an agent's intent"
    intent = S.ok(project, "orchestrator", *intent_args)["intent"]
    S.ok(project, "orchestrator", "effect", "done-by-owner", intent, "--source", "message:msg-77",
         "--set", f"url={POST_URL}")
    code, _ = S.run(project, "content-lead", "effect", "check", intent, "--result", "verified",
                    "--source", f"url:{POST_URL}", "--set", "note=live signed out")
    assert code == 3, "the registry names the reviewer as checker"
    S.ok(project, "post-checker", "effect", "check", intent, "--result", "verified",
         "--source", f"url:{POST_URL}", "--set", "note=live signed out")
    left = S.ok(project, "orchestrator", "effect", "open")
    assert left["open"] == [] and left["unchecked"] == []


def test_scenario_3_auto_rollback_stops_at_the_missing_host_adapter(project):
    """The website's auto rollback passes the generic checks; only the stage 2 adapter is missing."""
    rules = S.ok(project, "orchestrator", "policy", "render", "--factory", "website")
    code, out = S.run(project, "website-lead", "effect", "intent", "rollback_previous", "--factory", "website",
                      "--key", "incident_key=live-20261230,target_deploy=dpl_1", "--content-hash", "b" * 64,
                      "--auto", rules["policy_hash"])
    assert code == 9 and "examplehost" in out["error"]["message"]


def test_scenario_6_hand_off_between_factories(project):
    """The content lead's task waits on something the development factory provides."""
    plan = project / "factories" / "content" / "plans" / "launch-post" / "v1" / "work-plan.md"
    S.write(plan, "# Launch post\n\n## Tasks\n\n"
            "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n"
            "| T1 | Draft the launch post | build | drive:Content/launch/post.md; design:Content/launch/card "
            "| dev:release | text fits the brand doc; image is the approved card | S |\n"
            "| T2 | Check the launch post | review | | T1 | checker on another model passes | S |\n")
    # A frozen card plan in a hands-on factory starts only with the owner's approval of its hashes.
    S.write(plan.parent / "design.md", "---\nplan: launch-post\nversion: 1\nfactory: content\n---\n\n# Launch post\n")
    from nslib import ledger, plans, records
    hashes = plans.file_hashes(plan.parent)
    ctx = records.make_ctx(project, role="orchestrator", now=records.parse_time(S.NOW))
    ledger.append(ctx, "approval", factory="content", source="card:cmsg_01Example", hash=hashes[-1]["hash"],
                  fields={"request": "content-lead-20261230T090000Z-req1", "for": "plan", "approved_by": "owner",
                          "hashes": hashes})
    out = S.ok(project, "content-lead", "tasks", "from-plan", "--factory", "content", "--plan", plan,
               "--slug", "launch-post", "--version", "1", "--lead-number", "1")
    assert len(out["created"]) == 2
    assert S.ok(project, "validator", "config", "validate", "--all")["findings"] == []
    code, _ = S.run(project, "website-lead", "tasks", "update", "launch-post/v1/T1", "--stage", "build",
                    "--lead-number", "1")
    assert code == 3, "another factory's lead can't write this factory's tasks"
    # The development lead has the release task; the waiting lead writes the link.
    rel = S.record_file(project, "release.md", {
        "id": "release-1/v1/T1", "title": "Ship release 1", "kind": "build", "stage": "build", "size": "S",
        "done_when": ["release notes list the changes"]})
    S.ok(project, "dev-lead", "tasks", "create", "--factory", "dev", "--from", rel, "--lead-number", "1")
    links = S.ok(project, "content-lead", "tasks", "link", "launch-post/v1/T1", "--waits-on", "dev:release-1/v1/T1",
                 "--lead-number", "1")["links"]
    assert "release-1/v1/T1" in json.dumps(links)
    # When development reports the release, the orchestrator files a hand-off and records it.
    item = S.record_file(project, "hand-off.md", {
        "kind": "hand-off", "intake_kind": "post-request", "source": {"kind": "file", "id": "factories/dev/tasks/release-1__v1__T1.md"},
        "trust": "trusted", "fields": {"what": "launch post for release 1", "audience": "users", "publish-by": "2027-01-05"},
        "filed_by": "orchestrator", "received_at": S.NOW, "from_factory": "dev", "from_task": "release-1/v1/T1"})
    intake = S.ok(project, "orchestrator", "record", "write", "intake", "--factory", "content", "--from", item)
    S.ok(project, "orchestrator", "ledger", "append", "hand-off", "--factory", "content",
         "--source", "file:factories/dev/tasks/release-1__v1__T1.md", "--hash", intake["hash"],
         "--set", f"intake={intake['id']}", "--set", "to_factory=content")


def test_scenario_22_one_to_do_per_tool(project):
    """A connector's sign-in expires: its state is recorded under the tool's name, with no adapter involved."""
    S.ok(project, "orchestrator", "status", "rebuild", "--only", "tools")
    S.ok(project, "orchestrator", "status", "tool-result", "design", "--factory", "content",
         "--error", "auth: sign-in expired")
    tools = json.loads((project / "status" / "tools.json").read_text())["tools"]
    design = next(t for t in tools if t["name"] == "connector:design_tool")
    assert design["used_by"] == ["content:design"]
    assert design["last_error"] == "auth: sign-in expired"


def test_scenario_30_nothing_piles_up_while_the_owner_is_away(project):
    """Past approvals_waiting_max, new requests queue without a number; none is approved by silence."""
    cap = S.sketch("content")["type"]["approvals_waiting_max"]
    for n in range(cap + 1):
        req = S.record_file(project, f"req-{n}.md", {
            "short": f"Publish post {n}", "kind": "approval", "factory": "content", "what": f"Publish post {n}",
            "why": "Calendar", "urgency": "whenever", "deadline": None, "safe_default": "not published",
            "blocks": [], "for": "effect", "hash": f"{n:064x}", "evidence": [f"drive:Content/p{n}.md"],
            "effect_type": "publish_post", "undo": "Delete the post", "expires_at": "2027-01-06T10:00:00Z"})
        rid = S.ok(project, "content-lead", "record", "write", "request", "--factory", "content", "--from", req)["id"]
        if n < cap:
            S.ok(project, "orchestrator", "number", "give", "R", "--for", rid, "--hash", f"{n:064x}")
    S.ok(project, "orchestrator", "status", "rebuild", "--only", "waiting")
    waiting = json.loads((project / "status" / "waiting.json").read_text())
    assert len(waiting["items"]) == cap and len(waiting["queued"]) == 1


def test_steward_skips_the_commit_check_for_a_factory_with_no_code_host(project):
    out = S.run(project, "steward", "steward", "check", "--only", "commits")[1]
    assert not [f for f in out["flags"] if f.get("factory") == "content"]


# --- gaps (docs/genericity-check.md) ----------------------------------------------


def test_gap_1_setup_to_do_for_a_connector():
    t = S.sketch("content")["type"]
    t["setup"] = {"tool:design": [{"id": "sign-in", "text": "Sign in to the design tool.",
                                             "done_check": "A worker opened a design."}]}
    schema_validator(BASE + "schemas/config/factory-type.schema.json").validate(t)


def test_gap_2_policy_lists_only_effects_the_factory_can_do(project):
    S.ok(project, "orchestrator", "policy", "render", "--factory", "content")
    policy = (project / "factories" / "content" / "POLICY.md").read_text()
    assert "merge_code_pr" not in policy and "env_var_change" not in policy


@pytest.mark.xfail(reason="gap 3: the steward's commit check passes the repo's short name, not its address")
def test_gap_3_steward_reads_the_repo_address(project):
    out = S.run(project, "steward", "steward", "check", "--only", "commits")[1]
    assert not [f for f in out["flags"] if "owner/name" in str(f.get("evidence"))]


@pytest.mark.xfail(reason="gap 3: the steward's approvals check passes the repo's short name too")
def test_gap_3_a_plan_merge_is_checked_on_the_code_host(project, monkeypatch):
    """An approval given by a merge is re-read from the code host, at the repo's address."""
    from nslib import steward

    asked = []

    def fake_adapter(ctx, role, factory):
        def call(argv):
            repo = argv[argv.index("--repo") + 1]
            asked.append(repo)
            if "/" not in repo:
                raise steward.NsError("repo must be owner/name")
            return {"state": "merged", "merged": True, "merge_sha": "9" * 40}
        return {}, call

    monkeypatch.setattr(steward, "adapter", fake_adapter)
    req = S.record_file(project, "plan.md", {
        "short": "Merge the plan", "kind": "todo", "factory": "dev", "what": "Merge the plan PR",
        "why": "The merge approves the plan", "urgency": "today", "deadline": None, "safe_default": "not started",
        "blocks": [], "for": "plan", "evidence": ["pr:7"], "useful_until": "2027-01-06T10:00:00Z"})
    rid = S.ok(project, "dev-lead", "record", "write", "request", "--factory", "dev", "--from", req)["id"]
    S.ok(project, "orchestrator", "number", "give", "R", "--for", rid, "--hash", HASH)
    S.ok(project, "orchestrator", "ledger", "append", "approval", "--factory", "dev",
         "--source", "pr:7@" + "9" * 40, "--hash", HASH, "--set", f"request={rid}",
         "--set", "for=plan", "--set", "approved_by=owner")
    out = S.run(project, "steward", "steward", "check", "--only", "approvals", "--since", "2026-12-30T00:00:00Z")[1]
    assert "example-owner/app" in asked
    assert out["to_confirm"] == [], "a merge the code host can show is never left for the steward to read"


def test_gap_8_a_plan_approved_by_merge_needs_a_repo_and_a_code_host(project):
    f = project / "factories" / "content" / "type" / "type.yaml"
    t = yaml.safe_load(f.read_text())
    t["plan_home"]["approved_by"] = "merge"
    f.write_text(S.dump(t))
    S.lock(f.parent.parent, "content")
    findings = S.run(project, "validator", "config", "validate", "--all")[1]["findings"]
    assert {f["rule"] for f in findings} == {"plan-home"}
