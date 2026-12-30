"""Setup to-dos with a machine check (switch-on-fixes gap 8b): `setup todos` runs the check and reports
check_passed with its output; it never answers or withdraws anything itself."""

from __future__ import annotations

from pathlib import Path

import pytest

from apply_helpers import ok, todo_request
from nslib import records, setup_todos
from test_change_path import files, init_project, new_factory  # noqa: F401 (files is a fixture)


def _ledger_files(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in (root / "ledger").glob("*/*.md"))


def _by_step(out: dict) -> dict:
    return {t["step"]: t for t in out["todos"]}


@pytest.fixture
def project(files, monkeypatch):  # noqa: F811
    """A project with factory dev, whose tools also use the task store, which nightshift.yaml hasn't chosen."""
    root = init_project(files)
    new_factory(root, files)
    real = setup_todos.used_services
    monkeypatch.setattr(setup_todos, "used_services", lambda t, r: real(t, r) + ["task_store"])
    return root


def _set_task_store(root: Path, value: str):
    path = root / "nightshift.yaml"
    path.write_text(path.read_text().replace("task_store: null", f"task_store: {value}"))


def test_machine_check_reported_and_owner_only_left_alone(project):
    root = project
    before = _ledger_files(root)

    todos = _by_step(ok(root, "orchestrator", "setup", "todos", "--factory", "dev"))
    choose = todos["choose-task-store"]
    assert choose["check"] == {"config_set": "services.task_store"}
    assert choose["check_passed"] is False
    assert choose["check_output"] == "nightshift.yaml services.task_store is not set"
    owner_only = todos["code-sign-in"]
    assert not {"check", "check_passed", "check_output"} & set(owner_only)

    rid = todo_request(root, "setup:dev:choose-task-store", "dev")
    _set_task_store(root, "example-store")
    out = ok(root, "orchestrator", "setup", "todos", "--factory", "dev")
    todos = _by_step(out)
    choose = todos["choose-task-store"]  # still listed once raised, so its pass can be seen
    assert choose["request"] == rid
    assert choose["check_passed"] is True
    assert choose["check_output"] == "nightshift.yaml services.task_store is set"  # never the value
    assert choose["done"] is False  # setup todos never closes it by itself
    assert not {"check", "check_passed", "check_output"} & set(todos["code-sign-in"])
    assert todos["code-sign-in"]["done"] is False
    assert _ledger_files(root) == before  # setup todos wrote no ledger event

    # The orchestrator withdraws it, citing the check output; with the check passing it is done.
    ok(root, "orchestrator", "ledger", "append", "withdrawn", "--factory", "dev",
       "--source", f"file:requests/{rid}.md", "--set", f"request={rid}",
       "--set", f"reason=check passed: {choose['check_output']}")
    after = ok(root, "orchestrator", "setup", "todos", "--factory", "dev")
    assert _by_step(after)["choose-task-store"]["done"] is True
    assert after["incomplete"] == out["incomplete"] - 1


def test_chosen_and_never_raised_is_not_listed(project):
    _set_task_store(project, "example-store")
    todos = _by_step(ok(project, "orchestrator", "setup", "todos", "--factory", "dev"))
    assert "choose-task-store" not in todos
    assert "adapter-example-store" in todos  # the chosen adapter's own steps follow, as before


def test_withdrawn_without_a_passing_check_stays_open(project):
    rid = todo_request(project, "setup:dev:code-sign-in", "dev")
    ok(project, "orchestrator", "ledger", "append", "withdrawn", "--factory", "dev",
       "--source", f"file:requests/{rid}.md", "--set", f"request={rid}", "--set", "reason=joins another")
    assert _by_step(ok(project, "orchestrator", "setup", "todos", "--factory", "dev"))["code-sign-in"]["done"] is False


def test_check_kinds(tmp_path):
    (tmp_path / "factories" / "dev").mkdir(parents=True)
    (tmp_path / "nightshift.yaml").write_text("services:\n  code_host: example-host\n  task_store: null\n")
    (tmp_path / "factories/dev/factory.yaml").write_text("factory: dev\nrepos: [app]\n")
    run = setup_todos.run_check
    assert run(tmp_path, {"path_exists": "factories/dev/factory.yaml"}) == (
        True, "factories/dev/factory.yaml exists")
    assert run(tmp_path, {"path_exists": "factories/web"}) == (False, "factories/web is missing")
    assert run(tmp_path, {"config_set": "services.code_host"}) == (True, "nightshift.yaml services.code_host is set")
    assert run(tmp_path, {"config_set": "services.task_store"})[0] is False
    assert run(tmp_path, {"config_set": "services.uptime"})[0] is False
    assert run(tmp_path, {"config_set": "factories/dev/factory.yaml:repos"}) == (
        True, "factories/dev/factory.yaml repos is set")
    assert run(tmp_path, {"config_set": "factories/web/factory.yaml:repos"})[0] is False
    for bad in ({"path_exists": "../outside"}, {"path_exists": "/etc"}, {"shell": "true"},
                {"path_exists": "a", "config_set": "b"}, {"config_set": "nightshift.yaml:"}):
        with pytest.raises(records.BadRecord):
            run(tmp_path, bad)


def test_check_output_never_holds_the_value(tmp_path):
    (tmp_path / "nightshift.yaml").write_text("services:\n  code_host: example-secret-looking-value\n")
    passed, output = setup_todos.run_check(tmp_path, {"config_set": "services.code_host"})
    assert passed and "example-secret-looking-value" not in output


def test_links_out_of_nightshift_are_refused(tmp_path):
    root, outside = tmp_path / "nightshift", tmp_path / "elsewhere"
    root.mkdir()
    outside.mkdir()
    (outside / "other.yaml").write_text("key: 1\n")
    (root / "out").symlink_to(outside, target_is_directory=True)
    (root / "inner").mkdir()
    (root / "near").symlink_to(root / "inner", target_is_directory=True)
    for check in ({"path_exists": "out"}, {"path_exists": "out/other.yaml"}, {"config_set": "out/other.yaml:key"}):
        with pytest.raises(records.BadRecord):
            setup_todos.run_check(root, check)
    assert setup_todos.run_check(root, {"path_exists": "near"}) == (True, "near exists")  # a link that stays inside


def test_tools_entry_adapter_passes_the_choose_check(project, monkeypatch):
    """The to-do was raised while nothing named an adapter; a factory tools entry then names one."""
    rid = todo_request(project, "setup:dev:choose-task-store", "dev")
    real = setup_todos.eff.effective

    def with_store_tool(root, factory, *a, **k):
        out = real(root, factory, *a, **k)
        rules = dict(out[0])
        rules["tools"] = {**(rules.get("tools") or {}), "store": {"role": "task_store", "adapter": "example-store"}}
        return (rules, *out[1:])

    monkeypatch.setattr(setup_todos.eff, "effective", with_store_tool)
    choose = _by_step(ok(project, "orchestrator", "setup", "todos", "--factory", "dev"))["choose-task-store"]
    assert (project / "nightshift.yaml").read_text().count("task_store: null") == 1  # services still unset
    assert choose["request"] == rid
    assert choose["check_passed"] is True
    assert choose["check_output"] == "an adapter is chosen for the task store"
    assert "example-store" not in choose["check_output"]
