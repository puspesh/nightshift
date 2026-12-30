"""T6: one passing and one failing case per validator rule (docs/cli.md, config validate)."""
from __future__ import annotations

import copy

import pytest

from nslib import CheckFailed, NeedsOwner, NotFound, UsageError
from nslib import validate as v
from nslib.effective import files_to_body, parse_yaml
from t6_project import dump, good_spec, write_change, write_project


def findings(root, rule=None, **kw):
    out = v.validate(root, **kw)["findings"]
    return [f for f in out if rule is None or f["rule"] == rule]


@pytest.fixture
def spec():
    return good_spec()


def build(ns_root, spec, lock=True):
    return write_project(ns_root, spec, lock=lock)


def test_good_project_passes(ns_root, spec):
    root = build(ns_root, spec)
    assert findings(root) == []
    assert v.validate(root, factory="dev")["findings"] == []


# Each case: (rule, how to break the good project). The good project passing
# every rule is the passing case for all of them.
def _schema(s):
    s["factories"]["dev"]["factory"]["envelope"] = {"review_rounds": 3}


def _schema_effective(s):
    s["factories"]["dev"]["factory"]["mode"] = "sometimes"


def _names_place(s):
    s["factories"]["dev"]["type"]["areas"][0]["scope"] = {"elsewhere": ["**"]}
    s["factories"]["dev"]["type"]["scope"] = {"elsewhere": ["**"]}


def _names_service(s):
    s["nightshift"]["services"]["code_host"] = None


def _plan_home_files(s):
    s["factories"]["dev"]["type"]["plan_home"]["where"] = "project_files"


def _plan_home_no_repo(s):
    s["factories"]["dev"]["type"]["areas"][0]["scope"] = {"code": ["**"]}
    s["factories"]["dev"]["type"]["scope"] = {"code": ["**"]}


def _plan_home_no_merge(s):
    s["factories"]["dev"]["type"]["tools"]["code"] = {"role": "task_store"}


def _repos_missing(s):
    s["nightshift"].pop("repo_settings")


def _roles_lead(s):
    s["factories"]["dev"]["type"]["areas"][0]["lead"] = "coder"


def _roles_file(s):
    s["factories"]["dev"]["roles"] = {}


def _roles_tool(s):
    s["factories"]["dev"]["type"]["agents"]["coder"]["tools"] = ["nope"]


def _roles_no_reviewer(s):
    del s["factories"]["dev"]["type"]["agents"]["reviewer"]


def _area_inside(s):
    s["factories"]["dev"]["type"]["areas"].append({"name": "ops", "lead": "lead2", "scope": {"app": ["infra/**"]}})
    s["factories"]["dev"]["type"]["agents"]["lead2"] = {"kind": "lead", "lifetime": "persistent"}


def _area_across(s):
    s["factories"]["content"]["type"]["tools"]["drive"] = {"connector": "docs_drive"}
    s["factories"]["dev"]["type"]["tools"]["notes"] = {"connector": "docs_drive"}
    s["factories"]["dev"]["type"]["scope"]["notes"] = ["Content/blog/**"]
    s["factories"]["dev"]["type"]["areas"][0]["scope"]["notes"] = ["Content/blog/**"]


def _area_outside(s):
    s["factories"]["dev"]["type"]["scope"] = {"app": ["src/**"]}


def _provides_intake(s):
    s["factories"]["content"]["type"]["intake"][0]["from"] = ["factory:website"]


def _primary(s):
    s["factories"]["content"]["type"]["intake"].append(
        {"kind": "change-request", "from": ["owner"], "needs": ["what"], "primary": True})


def _primary_none(s):
    s["factories"]["dev"]["type"]["intake"][0]["primary"] = False
    s["factories"]["content"]["type"]["intake"].append({"kind": "change-request", "from": ["owner"], "needs": ["what"]})


def _principles_pack(s):
    s["factories"]["dev"]["pack"] = "# no ids here\n"


def _principles_clash(s):
    s["factories"]["dev"]["pack"] = "- P1: clash with the project's P1.\n"


def _principles_excluded(s):
    s["factories"]["dev"]["lock_extra"] = {"excluded_principles": [{"id": "D9", "why": "not in the pack"}]}


def _models_same(s):
    s["nightshift"]["models"] = {"default": "opus"}


def _models_unknown(s):
    s["factories"]["dev"]["type"]["agents"]["coder"]["model"] = "gpt-9"


def _models_reviewer_pinned(s):
    s["factories"]["dev"]["type"]["agents"]["reviewer"]["model"] = "opus"


def _other_model(s):
    s["nightshift"]["services"]["other_model"] = "example-model"
    s["factories"]["dev"]["type"]["tools"]["second_opinion"] = {"role": "other_model", "secret": "network"}
    s["factories"]["dev"]["type"]["agents"]["coder"]["tools"] = ["code", "second_opinion"]


def _scope_escape(s):
    s["factories"]["dev"]["type"]["areas"][0]["scope"] = {"app": ["src/../../other/**"]}


def _models_not_in_known(s):
    s["nightshift"]["models"]["known"] = ["opus"]


def _actions_unknown(s):
    s["factories"]["dev"]["factory"]["actions"] = {"launch_rocket": "approval"}


def _auto_never(s):
    s["factories"]["dev"]["factory"]["actions"] = {"env_var_change": "auto"}


def _auto_no_undo(s):
    reg = s["factories"]["content"]["registry"]["publish_post"]
    reg["undo"] = None
    s["factories"]["content"]["factory"]["actions"] = {"publish_post": "auto"}


def _registry_core_name(s):
    entry = copy.deepcopy(s["factories"]["content"]["registry"]["publish_post"])
    entry["name"] = "merge_code_pr"
    s["factories"]["dev"]["registry"]["merge_code_pr"] = entry


def _registry_unknown_tightening(s):
    s["factories"]["dev"]["registry"]["fly_drone"] = {"never_auto": True}


def _schedule_zone(s):
    s["factories"]["dev"]["type"]["triggers"][1]["cron"] = "CRON_TZ=Mars/Olympus 0 6 * * *"


def _schedule_order(s):
    s["nightshift"]["steward"] = "10:00"


def _project_zone(s):
    s["nightshift"]["time_zone"] = "Nowhere/Here"


def _secret(s):
    s["factories"]["dev"]["roles"]["lead.md"] = "# Lead\npassword: " + "Zq7" + "x9Lm2Pw4Kd8Rt\n"


def _email(s):
    s["principles"] += "Contact: someone" + "@" + "mail-provider.io\n"


CASES = [
    ("schema", _schema), ("schema", _schema_effective),
    ("names", _names_place), ("names", _names_service),
    ("repos", _repos_missing),
    ("plan-home", _plan_home_files), ("plan-home", _plan_home_no_repo), ("plan-home", _plan_home_no_merge),
    ("roles", _roles_lead), ("roles", _roles_file), ("roles", _roles_tool), ("roles", _roles_no_reviewer),
    ("area-overlap", _area_inside), ("area-overlap", _area_across), ("area-overlap", _area_outside),
    ("area-overlap", _scope_escape),
    ("provides", _provides_intake),
    ("primary", _primary), ("primary", _primary_none),
    ("principles", _principles_pack), ("principles", _principles_clash), ("principles", _principles_excluded),
    ("models", _models_same), ("models", _models_unknown), ("models", _models_reviewer_pinned),
    ("models", _models_not_in_known),
    ("other-model", _other_model),
    ("actions", _actions_unknown),
    ("auto-effects", _auto_never), ("auto-effects", _auto_no_undo),
    ("registry", _registry_core_name), ("registry", _registry_unknown_tightening),
    ("schedules", _schedule_zone), ("schedules", _schedule_order), ("schedules", _project_zone),
    ("secrets", _secret), ("secrets", _email),
]


@pytest.mark.parametrize("rule,breaker", CASES, ids=[f"{r}-{b.__name__}" for r, b in CASES])
def test_rule_fails(ns_root, spec, rule, breaker):
    breaker(spec)
    root = build(ns_root, spec)
    got = findings(root, rule)
    assert got, f"expected a {rule} finding; got {findings(root)}"
    assert all(set(f) == {"rule", "path", "message"} for f in got)


def test_every_rule_has_a_failing_case():
    assert {r for r, _ in CASES} == set(v.RULE_IDS) - {"lock"}  # lock: tests below


def test_secret_finding_never_shows_the_value(ns_root, spec):
    _secret(spec)
    root = build(ns_root, spec)
    text = repr(v.validate(root))
    assert "x9Lm2Pw4Kd8Rt" not in text


def test_reviewer_model_differs_when_worker_uses_reviewer_model(ns_root, spec):
    spec["factories"]["dev"]["type"]["agents"]["coder"]["model"] = "fable"
    root = build(ns_root, spec)
    assert findings(root, "models") == []  # reviewer falls back to models.default (opus)


def test_scope_with_tool_places_overlaps_only_in_the_same_place(ns_root, spec):
    spec["factories"]["dev"]["type"]["tools"]["notes"] = {"connector": "other_drive"}
    spec["factories"]["dev"]["type"]["scope"]["notes"] = ["Content/**"]
    spec["factories"]["dev"]["type"]["areas"][0]["scope"]["notes"] = ["Content/**"]
    root = build(ns_root, spec)
    assert findings(root, "area-overlap") == []


def test_tasks_depend_only_on_provided_names(ns_root, spec):
    root = build(ns_root, spec)
    tasks = root / "factories" / "content" / "tasks"
    tasks.mkdir()
    (tasks / "a__v1__T1.md").write_text("---\nid: a/v1/T1\ndepends: [\"dev:api-ready\"]\n---\n")
    assert findings(root, "provides") == []
    (tasks / "a__v1__T2.md").write_text("---\nid: a/v1/T2\ndepends: [\"dev:db-ready\", \"decision:x\"]\n---\n")
    got = findings(root, "provides")
    assert len(got) == 1 and "db-ready" in got[0]["message"]


def test_known_models_come_from_config(ns_root, spec):
    spec["nightshift"]["models"]["known"] = ["opus", "fable", "house-model"]
    spec["factories"]["dev"]["type"]["agents"]["coder"]["model"] = "house-model"
    root = build(ns_root, spec)
    assert findings(root, "models") == []
    assert "house-model" in v.known_models(spec["nightshift"])
    assert v.known_models({"models": {"default": "opus"}}) == {"opus", "sonnet", "haiku", "fable"}  # schema default


# --- lock ---------------------------------------------------------------------

def test_lock_matches(ns_root, spec):
    root = build(ns_root, spec)
    assert findings(root, "lock") == []


def test_lock_fails_when_type_changes(ns_root, spec):
    root = build(ns_root, spec)
    (root / "factories/dev/type/roles/extra.md").write_text("# slipped in\n")
    got = findings(root, "lock")
    assert got and "hash" in got[0]["message"]


def test_lock_fails_on_version(ns_root, spec):
    spec["factories"]["dev"]["lock_extra"] = {"version": "9.9.9"}
    root = build(ns_root, spec)
    assert findings(root, "lock")


def test_lock_missing_is_a_schema_finding(ns_root, spec):
    root = build(ns_root, spec, lock=False)
    assert any("type.lock.yaml" in f["path"] for f in findings(root, "schema"))


# --- scope globs --------------------------------------------------------------

@pytest.mark.parametrize("a,b,expected", [
    ("**", "src/x.py", True), ("src/**", "docs/**", False), ("src/*.py", "src/a.py", True),
    ("src/*.py", "src/*.md", False), ("a/**/z", "a/b/c/z", True), ("Content/**", "Content/blog/**", True),
    ("docs/plans/*", "docs/*/x", True), ("a/b", "a/b/c", False),
])
def test_globs_overlap(a, b, expected):
    assert v.globs_overlap(a, b) is expected
    assert v.globs_overlap(b, a) is expected


@pytest.mark.parametrize("a,b", [("src/../x/**", "docs/**"), ("/etc/**", "app/**")])
def test_escaping_patterns_overlap_everything(a, b):
    assert v.globs_overlap(a, b) and not v.glob_within(a, "**")


@pytest.mark.parametrize("inner,outer,expected", [
    ("src/**", "**", True), ("src/a.py", "src/*.py", True), ("src/**", "src/*", False),
    ("**", "src/**", False), ("infra/**", "src/**", False),
])
def test_glob_within(inner, outer, expected):
    assert v.glob_within(inner, outer) is expected


# --- with a change, and the output in the change file --------------------------

def test_change_is_validated_on_top(ns_root, spec):
    root = build(ns_root, spec)
    bad = dump({"factory": "dev", "envelope": {"review_rounds": 3}}) + "\n"
    write_change(root, "orchestrator-20261230T100000Z-ab12", {"factories/dev/factory.yaml": bad})
    assert findings(root, "schema", change="orchestrator-20261230T100000Z-ab12")
    assert findings(root) == []  # the project itself is unchanged
    assert parse_yaml((root / "factories/dev/factory.yaml").read_text())["asks_per_day"] == 3


def test_cli_writes_into_change(ns_root, spec):
    root = build(ns_root, spec)
    cid = "orchestrator-20261230T100000Z-ab12"
    good = dump({"factory": "dev", "asks_per_day": 2}) + "\n"
    path = write_change(root, cid, {"factories/dev/factory.yaml": good})
    ctx = {"root": root, "role": "validator", "run": "validator-20261230T100100Z-zz11"}
    out = v.cli(["validate", "--factory", "dev", "--change", cid, "--write-into-change"], ctx)
    assert out["findings"] == [] and len(out["checked_hash"]) == 64
    text = path.read_text()
    from nslib.effective import split_front_matter
    front, body = split_front_matter(text)
    assert front["validator"]["passed"] is True and front["validator"]["run"].startswith("validator-")
    assert "## Validator output" in body and "factories/dev/factory.yaml" in body  # the files block stays
    # A re-run with a finding replaces the block instead of adding a second one.
    bad = dump({"factory": "dev", "envelope": {"review_rounds": 3}}) + "\n"
    text = text.replace(good.strip(), bad.strip())
    path.write_text(text)
    with pytest.raises(CheckFailed) as e:
        v.cli(["validate", "--factory", "dev", "--change", cid, "--write-into-change"], ctx)
    assert e.value.result["findings"]
    front, body = split_front_matter(path.read_text())
    assert front["validator"]["passed"] is False
    assert body.count("## Validator output") == 1 and "schema:" in body


def test_cli_usage(ns_root, spec):
    root = build(ns_root, spec)
    with pytest.raises(UsageError):
        v.cli(["validate"], {"root": root})
    with pytest.raises(UsageError):
        v.cli(["validate", "--all", "--write-into-change"], {"root": root})
    with pytest.raises(NotFound):
        v.cli(["validate", "--factory", "nope"], {"root": root})
    assert v.cli(["validate", "--all"], {"root": root})["findings"] == []


def test_checked_hash_changes_with_the_rules(ns_root, spec):
    root = build(ns_root, spec)
    before = v.validate(root, factory="dev")["checked_hash"]
    cid = "orchestrator-20261230T100000Z-ab12"
    write_change(root, cid, {"factories/dev/factory.yaml": dump({"factory": "dev", "asks_per_day": 1}) + "\n"})
    assert v.validate(root, factory="dev", change=cid)["checked_hash"] != before


# --- check-hash ---------------------------------------------------------------

def _approve(root, files: dict, when="2026-12-30T10:00:00Z", rand="aa11"):
    ledger = root / "ledger" / "2026-12"
    ledger.mkdir(parents=True, exist_ok=True)
    eid = f"orchestrator-20261230T100000Z-{rand}"
    body = files_to_body({rel: (root / rel).read_text() for rel in files})
    (ledger / f"{eid}.md").write_text(
        f"---\nid: {eid}\nkind: change\nrole: orchestrator\nwritten_at: \"{when}\"\n---\n{body}")


def test_check_hash_matches_then_differs(ns_root, spec):
    root = build(ns_root, spec)
    _approve(root, ["nightshift.yaml", "factories/dev/factory.yaml", "factories/dev/type.lock.yaml",
                    "factories/content/factory.yaml", "factories/content/type.lock.yaml"])
    assert v.cli(["check-hash", "--all"], {"root": root}) == {"matches": True}
    (root / "factories/dev/factory.yaml").write_text(dump({"factory": "dev", "asks_per_day": 9}) + "\n")
    with pytest.raises(NeedsOwner) as e:
        v.check_hash(root, "dev")
    assert [m["file"] for m in e.value.result["mismatches"]] == ["factories/dev/factory.yaml"]
    assert v.check_hash(root, "content") == {"matches": True}


def test_check_hash_newest_approval_wins(ns_root, spec):
    root = build(ns_root, spec)
    _approve(root, ["factories/dev/factory.yaml", "factories/dev/type.lock.yaml"])
    (root / "factories/dev/factory.yaml").write_text(dump({"factory": "dev", "asks_per_day": 2}) + "\n")
    _approve(root, ["factories/dev/factory.yaml"], when="2026-12-30T11:00:00Z", rand="bb22")
    assert v.check_hash(root, "dev") == {"matches": True}


def test_check_hash_type_tree(ns_root, spec):
    root = build(ns_root, spec)
    _approve(root, ["factories/dev/factory.yaml", "factories/dev/type.lock.yaml"])
    (root / "factories/dev/type/roles/lead.md").write_text("# Lead, edited by hand\n")
    with pytest.raises(NeedsOwner) as e:
        v.check_hash(root, "dev")
    assert e.value.result["mismatches"][0]["file"] == "factories/dev/type/"


def test_check_hash_with_no_approval(ns_root, spec):
    root = build(ns_root, spec)
    with pytest.raises(NeedsOwner):
        v.check_hash(root, "dev")


# ---------------------------------------------------------------- repo settings and tool options
# Read from annotations on the service role's schema (x-repo-settings, x-tool-options).

@pytest.mark.parametrize("breaker, where, words", [
    (lambda s: s["nightshift"]["repo_settings"].update({"ghost": {"address": "acme/ghost", "visibility": "public"}}),
     "nightshift.yaml", "'ghost' isn't in repos"),
    (lambda s: s["nightshift"].pop("repo_settings"), "factories/dev/scope", "'app' has no repo_settings entry"),
    (lambda s: s["factories"]["dev"]["factory"].update({"tools": {"code": {"role": "code_host",
                                                        "options": {"base_branch": {"site": "main"}}}}}),
     "factories/dev/tools.code.options.base_branch", "'site' isn't a repo in this factory's scope"),
    (lambda s: s["factories"]["dev"]["factory"].update({"tools": {"code": {"role": "code_host",
                                                        "options": {"branch_prefix": "ns/"}}}}),
     "factories/dev/tools.code.options.branch_prefix", "take no option 'branch_prefix'"),
])
def test_repo_settings_and_tool_options(ns_root, spec, breaker, where, words):
    breaker(spec)
    got = findings(build(ns_root, spec), "repos")
    assert any(f["path"] == where and words in f["message"] for f in got), got


def test_base_branch_for_a_repo_in_scope_passes(ns_root, spec):
    spec["factories"]["dev"]["factory"]["tools"] = {"code": {"role": "code_host",
                                                    "options": {"base_branch": {"app": "nightshift-core"}}}}
    assert findings(build(ns_root, spec)) == []


def test_a_factory_with_no_repo_role_needs_no_repo_settings(ns_root, spec):
    spec["nightshift"]["repo_settings"] = {}
    got = findings(build(ns_root, spec))
    assert got and all(f["path"].startswith("factories/dev/") for f in got)  # content has no code host


@pytest.mark.parametrize("tools", [{"code": {"role": "code_host", "options": "x"}}, {"code": "oops"}])
def test_malformed_tool_gives_findings_not_a_crash(ns_root, spec, tools):
    spec["factories"]["dev"]["factory"]["tools"] = tools
    got = findings(build(ns_root, spec))
    assert any(f["rule"] == "schema" for f in got), got


def test_a_rule_that_raises_becomes_a_finding(ns_root, spec, monkeypatch):
    def broken(p):
        raise KeyError("boom")
    broken.__name__ = "rule_roles"
    monkeypatch.setattr(v, "RULES", [broken if r is v.rule_roles else r for r in v.RULES])
    got = findings(build(ns_root, spec))
    assert got == [{"rule": "roles", "path": "(validator)",
                    "message": "this rule couldn't finish (KeyError); fix the schema findings first"}]
