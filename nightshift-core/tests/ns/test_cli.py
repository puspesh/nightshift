"""ns.py itself: one JSON object on stdout, exit codes, the table, adapters."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import ns

from ns_helpers import SCRIPTS

NS = str(SCRIPTS / "ns.py")


def call(*args, cwd=None, stdin=None):
    p = subprocess.run([sys.executable, NS, *args], capture_output=True, text=True, cwd=cwd, input=stdin)
    lines = p.stdout.strip().splitlines()
    assert len(lines) == 1, p.stdout + p.stderr
    return p.returncode, json.loads(lines[0])


def test_id_and_hash(tmp_path):
    code, out = call("id", "new", "coder-1")
    assert code == 0 and out["ok"] and out["command"] == "id new" and out["id"].startswith("coder-1-")
    f = tmp_path / "a.txt"
    f.write_text("hello\r\n\r\n")
    code, out = call("hash", str(f))
    assert code == 0 and len(out["hash"]) == 64 and out["short"] == out["hash"][:4]
    code, same = call("hash", "-", stdin="hello\n")
    assert same["hash"] == out["hash"]
    code, out = call("hash", "--tree", str(tmp_path))
    assert code == 0
    assert call("hash", str(tmp_path / "missing"))[0] == 4
    assert call("id", "new", "Bad Role")[0] == 2


@pytest.mark.parametrize("args,code,name", [
    ([], 2, "usage"),
    (["nosuch"], 2, "usage"),
    (["--bogus", "x", "id"], 2, "usage"),
    (["flow"], 9, "not_enabled"),
    (["report"], 9, "not_enabled"),
    (["record", "write", "request", "--from", "x.md"], 2, "usage"),  # no role
    (["--now", "yesterday", "id", "new", "a"], 2, "usage"),
])
def test_errors_and_exit_codes(tmp_path, args, code, name):
    got, out = call("--root", str(tmp_path), *args)
    assert got == code and out["ok"] is False and out["error"]["code"] == name


def test_role_and_root_from_environment(tmp_path, monkeypatch):
    p = subprocess.run([sys.executable, NS, "status", "rebuild"], capture_output=True, text=True,
                       env={"NS_ROOT": str(tmp_path), "NS_ROLE": "dev-lead", "PATH": "/usr/bin:/bin"})
    out = json.loads(p.stdout)
    assert p.returncode == 3 and "orchestrator" in out["error"]["message"]


def test_module_not_built_exits_9(monkeypatch, capsys, tmp_path):
    monkeypatch.setitem(ns.TABLE, "effect", "nslib.not_built_yet")
    assert ns.main(["--root", str(tmp_path), "effect", "open"]) == 9
    out = json.loads(capsys.readouterr().out)
    assert out["error"]["code"] == "not_enabled" and out["command"] == "effect open"


def test_two_word_routes_and_result_on_errors(monkeypatch, capsys, tmp_path):
    from nslib import CheckFailed
    import types
    mod = types.ModuleType("nslib.fake_validate")

    def cli(argv, ctx):
        assert argv[0] == "validate" and ctx.command == "config validate"
        err = CheckFailed("1 finding")
        err.result = {"findings": [{"rule": "r1"}]}
        raise err

    mod.cli = cli
    monkeypatch.setitem(sys.modules, "nslib.fake_validate", mod)
    monkeypatch.setitem(ns.TABLE, "config validate", "nslib.fake_validate")
    assert ns.main(["--root", str(tmp_path), "config", "validate", "--all"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["findings"] == [{"rule": "r1"}] and out["error"]["code"] == "check_failed"


def test_a_bug_is_internal(monkeypatch, capsys, tmp_path):
    import types
    mod = types.ModuleType("nslib.buggy")
    mod.cli = lambda argv, ctx: 1 / 0
    monkeypatch.setitem(sys.modules, "nslib.buggy", mod)
    monkeypatch.setitem(ns.TABLE, "steward", "nslib.buggy")
    assert ns.main(["--root", str(tmp_path), "steward", "check"]) == 10
    out = json.loads(capsys.readouterr().out)
    assert out["error"]["code"] == "internal" and "ZeroDivisionError" in out["error"]["message"]


def test_adapter_dispatch(monkeypatch, capsys, tmp_path, effective_stub):
    effective_stub["development"] = {"tools": {"tasks": {"role": "task_store"}}}
    root = tmp_path / "nightshift"
    root.mkdir()
    (root / "nightshift.yaml").write_text("services:\n  task_store: example\n  code_host: null\n")
    adir = tmp_path / "adapters" / "task_store" / "example"
    adir.mkdir(parents=True)
    (adir / "adapter.yaml").write_text("adapter: example\nrole: task_store\noperations: [create, list]\n")
    (adir / "adapter.py").write_text(
        "def cli(argv, ctx):\n    return {'argv': argv, 'adapter': ctx.adapter['adapter']}\n")
    from nslib import adapters
    monkeypatch.setattr(adapters, "search_dirs", lambda role: [tmp_path / "adapters" / role])

    def run(*args):
        code = ns.main(["--root", str(root), *args])
        return code, json.loads(capsys.readouterr().out)

    code, out = run("tasks", "list", "--factory", "development")
    assert code == 0 and out["argv"] == ["list", "--factory", "development"] and out["adapter"] == "example"
    plan = tmp_path / "work-plan.md"  # outside any factory's plans folder, so the card plan gate lets it by
    plan.write_text("## Tasks\n")
    code, out = run("tasks", "from-plan", "--factory", "development", "--plan", str(plan), "--slug", "x",
                    "--version", "1")
    assert code == 0  # built on top of operations, not listed in the manifest
    code, out = run("tasks", "push")
    assert code == 9  # not an operation this adapter lists
    code, out = run("code", "pr-state", "--repo", "site", "--pr", "1")
    assert code == 9 and "no code_host adapter" in out["error"]["message"]
    # a factory's tool can name its own adapter
    effective_stub["website"] = {"tools": {"tasks": {"role": "task_store", "adapter": "other"}}}
    code, out = run("tasks", "list", "--factory", "website")
    assert code == 9 and "'other' is not installed" in out["error"]["message"]


def test_errors_name_paths_relative_to_the_root(run, ns_root):
    """No error shows an absolute path: paths are relative to the nightshift root."""
    rid = "orchestrator-20261230T101500Z-ab12"
    (ns_root / "requests").mkdir(exist_ok=True)
    (ns_root / "requests" / f"{rid}.md").write_text("---\nid: [unclosed\n---\n")
    code, out = run("record", "show", rid)
    assert code != 0 and not out["ok"]
    text = json.dumps(out)
    assert str(ns_root) not in text and str(ns_root.resolve()) not in text
    assert f"requests/{rid}.md" in out["error"]["message"]


def test_one_task_id_pattern():
    """The task id pattern is read from schemas/records/common.json, by records and the task files adapter."""
    from nslib import records
    sys.path.insert(0, str(SCRIPTS.parents[2] / "adapters" / "task_store" / "files"))
    try:
        import adapter
    finally:
        sys.path.pop(0)
    pattern = records.schema("common")["$defs"]["task_id"]["pattern"]
    assert records.TASK_ID_RE.pattern == pattern
    assert adapter.TASK_ID is records.TASK_ID_RE
