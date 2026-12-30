"""T6: tighten vs loosen by the spec's fixed list (docs/config.md, Merge rules)."""
from __future__ import annotations


import pytest

from nslib import UsageError
from nslib.classify import classify, cli
from t6_project import dump, good_spec, write_change, write_project

CID = "orchestrator-20261230T100000Z-cc33"


@pytest.fixture
def root(ns_root):
    return write_project(ns_root, good_spec())


def fac(root, overrides: dict, name="dev", command="/factory dev change"):
    body = dump({"factory": name, **overrides}) + "\n"
    write_change(root, CID, {f"factories/{name}/factory.yaml": body}, factory=name, command=command)
    return classify(root, CID)


TIGHTER = [
    ({"asks_per_day": 1}, "lower limits"),                          # down: 3 -> 1
    ({"asks_per_day": 3, "envelope": {"threads_at_once": 1}}, "lower limits"),  # merge child, down
    ({"asks_per_day": 3, "envelope": {"largest_plan": "M"}}, "a stricter setting: lower limits or fewer auto actions"),
    ({"asks_per_day": 3, "guardrails": ["Never touch billing."]}, "an extra check"),  # grow from none
    ({"asks_per_day": 3, "agents": {"coder": {"kind": "worker", "lifetime": "transitory", "tools": []}}},
     "fewer auto actions or tools"),                                # shrink a grant
    ({"asks_per_day": 3, "stage_wait_limits": {"review": "1h"}}, "lower limits"),  # below the default 2h
    ({"asks_per_day": 3, "scope": {"app": ["src/**"]}}, "fewer auto actions or tools"),
]


@pytest.mark.parametrize("overrides,label", TIGHTER)
def test_tightenings(root, overrides, label):
    out = fac(root, overrides)
    assert out["class"] == "tighten", out
    assert label in [r["rule"] for r in out["reasons"]]


LOOSER = [
    ({"asks_per_day": 9}, "a higher cap"),
    ({"asks_per_day": 3, "mode": "automatic"}, "a looser setting, such as a write moved to auto"),
    ({"asks_per_day": 3, "actions": {"merge_code_pr": "auto"}}, "a looser setting, such as a write moved to auto"),
    ({"asks_per_day": 3, "tools": {"host": {"role": "host"}}}, "a new tool, target, scope or other entry"),
    ({"asks_per_day": 3, "agents": {"reviewer": {"kind": "reviewer", "lifetime": "transitory", "model": "opus"}}},
     "unlisted: a changed field"),                                  # a model change
    ({"asks_per_day": 3, "agents": {"extra": {"kind": "worker", "lifetime": "transitory"}}}, "a role added or removed"),
    ({"asks_per_day": 3, "triggers": [{"kind": "request"}, {"kind": "schedule", "cron": "CRON_TZ=UTC 0 1 * * *"}]},
     "unlisted: a changed field"),                                  # a schedule change
    ({"asks_per_day": 3, "stage_wait_limits": {"review": "9h"}}, "a higher cap"),
    ({"asks_per_day": 3, "targets": [{"name": "site", "kind": "site", "url": "https://example.invalid"}]},
     "a new tool, target, scope or other entry"),
]


@pytest.mark.parametrize("overrides,label", LOOSER)
def test_loosenings(root, overrides, label):
    out = fac(root, overrides)
    assert out["class"] == "loosen", out
    assert out["class_rule"] == label or label in [r["rule"] for r in out["reasons"]]


def test_mixed_is_loosen(root):
    out = fac(root, {"asks_per_day": 1, "mode": "automatic"})
    assert out["class"] == "loosen"
    assert {r["direction"] for r in out["reasons"]} == {"tighten", "loosen"}


def test_removing_an_auto_action_tightens(root):
    spec = good_spec()
    spec["factories"]["dev"]["factory"]["actions"] = {"merge_code_pr": "auto"}
    r = write_project(root.parent / "other", spec)
    out = fac(r, {"asks_per_day": 3})  # drops the override: back to approval
    assert out["class"] == "tighten"


def test_pause_is_tighten(root):
    write_change(root, CID, {}, factory="dev", command="/factory dev pause")
    assert classify(root, CID)["class_rule"] == "a pause"
    write_change(root, "orchestrator-20261230T100000Z-dd44", {}, factory=None, command="/factory all pause")
    assert classify(root, "orchestrator-20261230T100000Z-dd44")["class"] == "tighten"


def test_resume_is_loosen_by_default(root):
    write_change(root, CID, {"factories/dev/factory.yaml": dump({"factory": "dev"}) + "\n"},
                 command="/factory dev resume")
    assert classify(root, CID)["class"] == "loosen"  # asks_per_day goes back up to the type's 5


def test_no_change_is_unlisted(root):
    same = (root / "factories/dev/factory.yaml").read_text()
    write_change(root, CID, {"factories/dev/factory.yaml": same})
    assert classify(root, CID) == {"class": "loosen", "class_rule": "unlisted", "reasons": []}


@pytest.mark.parametrize("command", ["/factory dev resume", "/factory dev end", "give the lead merge rights"])
def test_commands_with_no_files_loosen(root, command):
    write_change(root, CID, {}, command=command)
    assert classify(root, CID)["class"] == "loosen"


def _lock_with(root, **extra):
    from nslib.effective import parse_yaml
    lock = parse_yaml((root / "factories/dev/type.lock.yaml").read_text())
    lock.update(extra)
    return dump(lock) + "\n"


def test_leaving_out_a_principle_loosens(root):
    write_change(root, CID, {"factories/dev/type.lock.yaml":
                             _lock_with(root, excluded_principles=[{"id": "D2", "why": "not needed"}])})
    out = classify(root, CID)
    assert out["class"] == "loosen" and "principles left out" in out["class_rule"]


def test_lock_alone_loosens(root):
    write_change(root, CID, {"factories/dev/type.lock.yaml":
                             _lock_with(root, source={"repo": "example-owner/other", "commit": "fff0000"})})
    assert classify(root, CID)["class_rule"] == "unlisted: type.lock.yaml changed without its type"


def test_one_type_file_is_laid_on_top(root):
    """A change carrying only the type's registry: an extra check tightens, end to end."""
    reg = (root / "factories/dev/type/registry.yaml").read_text()
    reg += "env_var_change:\n  pre_check:\n    - id: two-eyes\n      text: A second look.\n"
    write_change(root, CID, {"factories/dev/type/registry.yaml": reg})
    out = classify(root, CID)
    assert out["class"] == "tighten" and out["class_rule"] == "an extra check", out
    write_change(root, "orchestrator-20261230T100000Z-ff66",
                 {"factories/dev/type/roles/lead.md": "# Lead\nMay merge alone.\n"})
    assert classify(root, "orchestrator-20261230T100000Z-ff66")["class"] == "loosen"


@pytest.mark.parametrize("pattern", ["src/../**", "/etc/**", "src/../../other/**"])
def test_escaping_scope_is_never_narrower(root, pattern):
    out = fac(root, {"asks_per_day": 3, "scope": {"app": [pattern]}})
    assert out["class"] == "loosen"


def test_project_threads_max(root):
    ns = (root / "nightshift.yaml").read_text()
    write_change(root, CID, {"nightshift.yaml": ns.replace("threads_max: 6", "threads_max: 4")}, factory=None)
    assert classify(root, CID)["class_rule"] == "lower limits"
    write_change(root, "orchestrator-20261230T100000Z-ff66",
                 {"nightshift.yaml": ns.replace("threads_max: 6", "threads_max: 8")}, factory=None)
    assert classify(root, "orchestrator-20261230T100000Z-ff66")["class_rule"] == "a higher cap"


def test_principles_edit_is_loosen(root):
    write_change(root, CID, {"principles.md": "# Principles\n\n| P1 | Simpler. |\n"}, factory=None,
                 command="/factory principles edit")
    out = classify(root, CID)
    assert out["class"] == "loosen" and "principles.md" in out["class_rule"]


def test_new_factory_is_loosen(root):
    tdir = root / "factories/dev/type"
    files = {f"factories/extra/type/{p.relative_to(tdir).as_posix()}": p.read_text()
             for p in tdir.rglob("*") if p.is_file()}
    files["factories/extra/factory.yaml"] = "factory: extra\n"
    write_change(root, CID, files, factory="extra", command="/factory new devtype")
    assert classify(root, CID)["class_rule"] == "a new factory"


def test_registry_extra_check_tightens_new_effect_loosens(root):
    reg = root / "factories/dev/type/registry.yaml"
    tighter = reg.read_text() + "env_var_change:\n  never_auto: true\n  pre_check:\n    - id: two-eyes\n      text: A second look.\n"
    write_change(root, CID, {"factories/dev/type/registry.yaml": tighter,
                             "factories/dev/type/type.yaml": (root / "factories/dev/type/type.yaml").read_text(),
                             "factories/dev/type/principles.md": (root / "factories/dev/type/principles.md").read_text(),
                             "factories/dev/type/roles/lead.md": "# Lead\n",
                             "factories/dev/type/roles/worker.md": "# Worker\n"})
    out = classify(root, CID)
    assert out["class"] == "tighten", out
    assert "an extra check" in [r["rule"] for r in out["reasons"]]

    entry = dump({"fly_drone": {"name": "fly_drone"}}) + "\n"
    write_change(root, "orchestrator-20261230T100000Z-ee55", {"factories/dev/type/registry.yaml": reg.read_text() + entry,
                 "factories/dev/type/type.yaml": (root / "factories/dev/type/type.yaml").read_text(),
                 "factories/dev/type/principles.md": (root / "factories/dev/type/principles.md").read_text(),
                 "factories/dev/type/roles/lead.md": "# Lead\n", "factories/dev/type/roles/worker.md": "# Worker\n"})
    assert classify(root, "orchestrator-20261230T100000Z-ee55")["class_rule"] == "a new effect type"


def test_new_executor_loosens(root):
    reg = root / "factories/content/type/registry.yaml"
    text = reg.read_text().replace('who:\n      - "owner"\n      - "lead"', 'who:\n      - "owner"\n      - "lead"\n      - "worker"')
    assert text != reg.read_text()
    tdir = root / "factories/content/type"
    files = {f"factories/content/type/{p.relative_to(tdir).as_posix()}": p.read_text()
             for p in tdir.rglob("*") if p.is_file()}
    files["factories/content/type/registry.yaml"] = text
    write_change(root, CID, files, factory="content")
    out = classify(root, CID)
    assert out["class_rule"] == "a new executor or undo for an effect"


def test_role_file_edit_is_loosen(root):
    tdir = root / "factories/dev/type"
    files = {f"factories/dev/type/{p.relative_to(tdir).as_posix()}": p.read_text() for p in tdir.rglob("*") if p.is_file()}
    files["factories/dev/type/roles/lead.md"] = "# Lead\nMay now merge on its own.\n"
    write_change(root, CID, files)
    out = classify(root, CID)
    assert out["class"] == "loosen" and out["class_rule"].startswith("unlisted")


def test_project_settings(root):
    ns = (root / "nightshift.yaml").read_text()
    write_change(root, CID, {"nightshift.yaml": ns.replace('"reviewer": "fable"', '"reviewer": "sonnet"')
                             .replace("reviewer: \"fable\"", "reviewer: \"sonnet\"")}, factory=None)
    assert classify(root, CID)["class"] == "loosen"  # a model change


def test_cli(root):
    fac(root, {"asks_per_day": 1})
    out = cli(["classify", "--change", CID], {"root": root})
    assert out["class"] == "tighten" and out["reasons"]
    with pytest.raises(UsageError):
        cli(["classify"], {"root": root})


def test_safety_entries_come_from_the_schema_annotation():
    """Which switched-off entries loosen is read from x-safety on the items schema, not from code."""
    from pathlib import Path

    from nslib import classify, effective as eff
    items = eff.schemas()[eff.BASE + "schemas/config/definition.schema.json"]["$defs"]["triggers"]["items"]
    assert items["x-safety"] == {"kind": ["alert"]}
    assert classify._is_safety({"kind": "alert"}, items)
    assert not classify._is_safety({"kind": "schedule"}, items)
    assert classify._is_safety({"kind": "schedule"}, {"x-safety": {"kind": ["schedule"]}})
    assert "alert" not in Path(classify.__file__).read_text().split('"""', 2)[2]  # no kind named in the code
