"""The task files adapter: the task store operations and the single-writer rule."""

import json
from pathlib import Path

import pytest

from nslib import NotFound, Refused, UsageError, records

from taskstore_support import ADAPTER_DIR, agent, write_agents

T1 = "pricing-toggle/v1/T1"
T2 = "pricing-toggle/v1/T2"


def make(tasks, task_id=T1, role="dev-lead", n=1, *extra):
    return tasks("create", "--lead-number", str(n), "--set", f"id={task_id}", "--set", "title=Toggle UI",
                 "--set", "done_when=preview shows the toggle", *extra, role=role)


def test_create_writes_one_file_per_task(tasks, project):
    out = make(tasks)
    assert out["id"] == T1
    assert out["path"] == "factories/development/tasks/pricing-toggle__v1__T1.md"
    got = tasks("get", T1)
    t = got["task"]
    assert (t["factory"], t["stage"], t["blocked"], t["owner"], t["plan_task"]) == \
        ("development", "ready", False, "dev-lead", T1)
    assert t["role"] == "dev-lead" and t["lead_number"] == 1 and t["skill"]
    assert got["history"] == [{"at": "2026-12-30T10:00:00Z", "actor": "dev-lead", "lead_number": 1,
                               "change": "created"}]
    # The file is a valid task record by T4's check.
    ctx = records.make_ctx(project, role="dev-lead")
    assert records.check_record(ctx, project / out["path"]) == []


def test_create_refuses_overwrite_and_bad_ids(tasks):
    make(tasks)
    with pytest.raises(Refused, match="already exists"):
        make(tasks)
    with pytest.raises(UsageError):
        make(tasks, "Pricing/v1/T1")


@pytest.mark.parametrize("role,n,match", [
    ("dev-lead", 2, "stale lead number"),
    ("coder-1", 1, "not a lead"),
    ("site-lead", 1, "leads 'website'"),
])
def test_writes_refused_unless_the_factorys_current_lead(tasks, role, n, match):
    make(tasks)
    with pytest.raises(Refused, match=match):
        tasks("update", T1, "--factory", "development", "--lead-number", str(n), "--stage", "build", role=role)
    with pytest.raises(UsageError, match="--lead-number"):
        tasks("update", T1, "--stage", "build")


def test_replaced_lead_old_number_refused_new_accepted(tasks, project):
    make(tasks)
    write_agents(project, [agent("dev-lead", "lead", "development", 2)])  # after agents raise-lead
    with pytest.raises(Refused, match="stale"):
        tasks("update", T1, "--lead-number", "1", "--stage", "build")
    out = tasks("update", T1, "--lead-number", "2", "--stage", "build", now="2026-12-30T11:00:00Z")
    assert out == {"id": T1, "stage": "build", "changed": True}
    got = tasks("get", T1)
    assert got["task"]["stage_since"] == "2026-12-30T11:00:00Z"
    assert got["history"][-1] == {"at": "2026-12-30T11:00:00Z", "actor": "dev-lead", "lead_number": 2,
                                  "change": "stage ready -> build"}


def test_update_stages_and_fields(tasks):
    make(tasks)
    assert tasks("update", T1, "--lead-number", "1", "--stage", "build")["changed"]
    assert not tasks("update", T1, "--lead-number", "1", "--stage", "build")["changed"]
    with pytest.raises(UsageError, match="tasks close"):
        tasks("update", T1, "--lead-number", "1", "--stage", "done")
    with pytest.raises(UsageError, match="stage must be"):
        tasks("update", T1, "--lead-number", "1", "--stage", "shipped")
    for frozen in ("done_when=anything", "factory=website", "history=[]", "checks=[]"):
        with pytest.raises(UsageError, match="can't change"):
            tasks("update", T1, "--lead-number", "1", "--set", frozen)
    tasks("update", T1, "--lead-number", "1", "--set", "owner=coder-1")
    assert tasks("get", T1)["task"]["owner"] == "coder-1"


def test_blocked_flag_adds_and_takes_back_what_it_waits_on(tasks):
    make(tasks, T1, "dev-lead", 1, "--set", 'waits_on=["website:pricing-live"]')
    tasks("update", T1, "--lead-number", "1", "--blocked", "requests-x")
    t = tasks("get", T1)["task"]
    assert t["blocked"] is True and t["waits_on"] == ["website:pricing-live", "requests-x"]
    assert [x["id"] for x in tasks("list", "--blocked")["tasks"]] == [T1]
    tasks("update", T1, "--lead-number", "1", "--unblock")
    t = tasks("get", T1)["task"]
    assert t["blocked"] is False and t["waits_on"] == ["website:pricing-live"]
    with pytest.raises(UsageError):
        tasks("update", T1, "--lead-number", "1", "--blocked", "x", "--unblock")


def test_close_and_done_tasks_never_change(tasks):
    make(tasks)
    assert tasks("close", T1, "--lead-number", "1")["closed_reason"] == "done"
    t = tasks("get", T1)["task"]
    assert t["stage"] == "done" and t["closed_reason"] == "done"
    for argv in (["update", T1, "--stage", "build"], ["close", T1], ["label", T1, "--add", "x"]):
        with pytest.raises(Refused, match="done"):
            tasks(*argv, "--lead-number", "1")


def test_labels_and_the_fixed_factory_label(tasks):
    make(tasks)
    assert tasks("label", T1, "--lead-number", "1", "--add", "pricing")["labels"] == ["development", "pricing"]
    assert tasks("label", T1, "--lead-number", "1", "--remove", "pricing")["labels"] == ["development"]
    for name in ("development", "website"):
        with pytest.raises(Refused, match="factory's label"):
            tasks("label", T1, "--lead-number", "1", "--add", name)
    with pytest.raises(Refused):
        tasks("label", T1, "--lead-number", "1", "--remove", "development")


def test_cross_factory_link(tasks):
    make(tasks)
    make(tasks, "launch-post/v1/T1", "site-lead")
    with pytest.raises(NotFound):
        tasks("link", T1, "--lead-number", "1", "--waits-on", "website:launch-post/v1/T9")
    out = tasks("link", T1, "--lead-number", "1", "--waits-on", "website:launch-post/v1/T1")
    assert out["links"] == [{"factory": "website", "task": "launch-post/v1/T1", "relation": "waits-on"}]
    # Linking twice changes nothing; same-factory ids need no prefix.
    make(tasks, T2)
    tasks("link", T1, "--lead-number", "1", "--waits-on", "website:launch-post/v1/T1")
    assert len(tasks("link", T1, "--lead-number", "1", "--waits-on", T2)["links"]) == 2
    # The website's lead can't write the development task it is linked from.
    with pytest.raises(Refused):
        tasks("link", T1, "--factory", "development", "--lead-number", "1", "--waits-on", T2, role="site-lead")


def test_list_and_get_across_factories(tasks):
    make(tasks)
    make(tasks, T2)
    make(tasks, T1, "site-lead")  # same id in another factory
    tasks("update", T2, "--lead-number", "1", "--stage", "review")
    assert len(tasks("list")["tasks"]) == 3
    assert [t["id"] for t in tasks("list", "--factory", "development", "--stage", "review")["tasks"]] == [T2]
    with pytest.raises(UsageError, match="several factories"):
        tasks("get", T1)
    assert tasks("get", T1, "--factory", "website")["task"]["factory"] == "website"
    with pytest.raises(NotFound):
        tasks("get", "pricing-toggle/v1/T7")


def test_split_needs_parent_and_decision(tasks):
    with pytest.raises(NotFound, match="no parent"):
        make(tasks, "pricing-toggle/v1/T1.1", "dev-lead", 1, "--set", "decision=D3")
    make(tasks)
    with pytest.raises(UsageError, match="decision"):
        make(tasks, "pricing-toggle/v1/T1.1")
    make(tasks, "pricing-toggle/v1/T1.1", "dev-lead", 1, "--set", "decision=D3")
    assert tasks("get", "pricing-toggle/v1/T1.1")["task"]["plan_task"] == T1


def test_area_lead_writes_only_its_areas_tasks(tasks, project):
    write_agents(project, [agent("dev-lead", "lead", "development", 1, area="app"),
                           agent("docs-lead", "lead", "development", 1, area="docs")])
    make(tasks)
    assert tasks("get", T1)["task"]["area"] == "app"
    with pytest.raises(Refused, match="area"):
        tasks("update", T1, "--lead-number", "1", "--stage", "build", role="docs-lead")


def test_several_leads_need_matching_areas(tasks, project):
    # A task made with no area can't be written once the factory has two leads.
    make(tasks)
    write_agents(project, [agent("dev-lead", "lead", "development", 1, area="app"),
                           agent("docs-lead", "lead", "development", 1, area="docs")])
    for role in ("dev-lead", "docs-lead"):
        with pytest.raises(Refused, match="area"):
            tasks("update", T1, "--lead-number", "1", "--stage", "build", role=role)
    # A lead entry without an area can't write at all while there are several leads.
    write_agents(project, [agent("dev-lead", "lead", "development", 1),
                           agent("docs-lead", "lead", "development", 1, area="docs")])
    with pytest.raises(Refused, match="needs an area"):
        make(tasks, T2)


def test_manifest_matches_its_schema():
    manifest = records.parse_yaml((ADAPTER_DIR / "adapter.yaml").read_text())
    validate = pytest.importorskip("nslib.validate")
    assert validate.schema_errors(manifest, "https://schemas.nightshift.invalid/schemas/adapters/task-store.schema.json") == []


def test_through_ns_py(project, capsys):
    ns = pytest.importorskip("ns")

    def run(*argv):
        code = ns.main(["--root", str(project), "--role", "dev-lead", "--now", "2026-12-30T10:00:00Z", *argv])
        return code, json.loads(capsys.readouterr().out)

    code, out = run("tasks", "create", "--lead-number", "1", "--set", f"id={T1}", "--set", "title=Toggle",
                    "--set", "done_when=shows")
    assert code == 0 and out["ok"] and out["command"] == "tasks create" and out["id"] == T1
    code, out = run("tasks", "update", T1, "--lead-number", "3", "--stage", "build")
    assert code == 3 and out["error"]["code"] == "refused"
    code, out = run("tasks", "push")
    assert code == 9  # sync: none, so push isn't an operation
    code, out = run("tasks", "get", T1)
    assert code == 0 and out["history"][0]["change"] == "created"
