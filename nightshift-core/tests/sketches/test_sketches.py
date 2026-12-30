"""T16: the genericity check, as far as it can be run.

types/_sketches/content.yaml and website.yaml are laid out as one made-up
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


def test_content_sketch_has_no_repo_and_no_code_host():
    t = S.sketch("content")["type"]
    assert "code_host" not in t["services"]["required"] + t["services"]["optional"]
    assert t["plan_home"]["where"] == "project_files"
    assert all("connector" in tool or tool.get("role") == "task_store" for tool in t["tools"].values())


def test_three_factories_validate_together(project):
    out = S.ok(project, "validator", "config", "validate", "--all")
    assert out["findings"] == []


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
                "--set", "for=effect", "--set", "approved_by=owner")["id"]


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


def test_scenario_2_auto_action_stops_at_the_missing_host_adapter(project):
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
    out = S.ok(project, "content-lead", "tasks", "from-plan", "--factory", "content", "--plan", plan,
               "--slug", "launch-post", "--version", "1", "--lead-number", "1")
    assert len(out["created"]) == 2
    assert S.ok(project, "validator", "config", "validate", "--all")["findings"] == []
    code, _ = S.run(project, "website-lead", "tasks", "update", "launch-post/v1/T1", "--stage", "build",
                    "--lead-number", "1")
    assert code == 3, "another factory's lead can't write this factory's tasks"


def test_scenario_22_one_to_do_per_tool(project):
    """A connector's sign-in expires: its state is recorded under the tool's name, with no adapter involved."""
    S.ok(project, "orchestrator", "status", "rebuild", "--only", "tools")
    S.ok(project, "orchestrator", "status", "tool-result", "design", "--error", "auth: sign-in expired")
    tools = json.loads((project / "status" / "tools.json").read_text())["tools"]
    design = next(t for t in tools if t["name"] == "design")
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


@pytest.mark.xfail(reason="gap 1: setup to-dos can't be declared for a connector")
def test_gap_1_setup_to_do_for_a_connector():
    t = S.sketch("content")["type"]
    t["setup"] = {"connector:design_tool": [{"id": "sign-in", "text": "Sign in to the design tool.",
                                             "done_check": "A worker opened a design."}]}
    schema_validator(BASE + "schemas/config/factory-type.schema.json").validate(t)


@pytest.mark.xfail(reason="gap 2: a factory's policy lists core effect types for services it doesn't use")
def test_gap_2_policy_lists_only_effects_the_factory_can_do(project):
    S.ok(project, "orchestrator", "policy", "render", "--factory", "content")
    policy = (project / "factories" / "content" / "POLICY.md").read_text()
    assert "merge_code_pr" not in policy and "env_var_change" not in policy


@pytest.mark.xfail(reason="gap 3: the steward's commit check passes the repo's short name, not its address")
def test_gap_3_steward_reads_the_repo_address(project):
    out = S.run(project, "steward", "steward", "check", "--only", "commits")[1]
    assert not [f for f in out["flags"] if "owner/name" in str(f.get("evidence"))]
