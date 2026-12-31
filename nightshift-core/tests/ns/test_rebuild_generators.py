"""status-generators T4: `ns.py flow`, `ns.py releases` and `status rebuild` write flow.json and
releases.json (plan status-generators v1, acceptance check 7).

Both files are written after the other status files and before page.json, which reads them, and
each only when its content changed. Only the orchestrator runs `releases`, which gives P-numbers.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "releases"))
from releases_support import NOW, Project  # noqa: E402  (the same made-up project as the releases tests)

import ns  # noqa: E402
from nslib import records, status  # noqa: E402

ORDER = ("waiting", "schedules", "tools", "flow", "releases", "page")


@pytest.fixture
def p(ns_root, tmp_path, monkeypatch):
    project = Project(ns_root, tmp_path, monkeypatch)
    project.effect(2)  # a merge that was deployed: one release
    return project


def run(p, capsys, *args, role="orchestrator", now=NOW):
    capsys.readouterr()
    code = ns.main(["--root", str(p.root), "--role", role, "--now", now.strftime("%Y-%m-%dT%H:%M:%SZ"), *args])
    return code, json.loads(capsys.readouterr().out)


def rebuild(p, now=NOW, only=None):
    ctx = records.make_ctx(p.root, role="orchestrator", now=now, command="status rebuild")
    try:
        return status.rebuild(ctx, only)
    except records.CheckFailed as exc:  # agents.json findings don't stop the files being written
        return exc.result


def read(p, name):
    return json.loads((p.root / "status" / name).read_text())


def test_flow_and_releases_run_and_write_their_files(p, capsys):
    code, out = run(p, capsys, "flow")
    assert code == 0, out
    assert set(out) >= {"stages", "bottleneck", "factories", "written"}
    assert read(p, "flow.json")["stages"] == out["stages"]
    code, out = run(p, capsys, "releases")
    assert code == 0, out
    assert [r["number"] for r in out["releases"]] == ["P-1"] and out["numbered"] == ["P-1"]
    assert read(p, "releases.json")["releases"] == out["releases"]


def test_a_second_run_writes_nothing(p, capsys):
    run(p, capsys, "flow")
    run(p, capsys, "releases")
    code, out = run(p, capsys, "flow")  # the same clock: flow's waits are measured from it
    assert code == 0 and "unchanged" in out and "written" not in out, out
    code, out = run(p, capsys, "releases", now=NOW + timedelta(minutes=5))
    assert code == 0 and "unchanged" in out and "written" not in out and out["numbered"] == [], out


@pytest.mark.parametrize("command", ["releases", "flow"])
def test_another_role_is_refused(p, capsys, command):
    code, out = run(p, capsys, command, role="acme-lead")
    assert code == 3, out
    assert not (p.root / "status" / f"{command}.json").exists()


def test_neither_takes_arguments(p, capsys):
    for command in ("flow", "releases"):
        code, _ = run(p, capsys, command, "--extra")
        assert code == 2


def test_status_rebuild_writes_both_and_gives_the_number(p):
    out = rebuild(p)
    assert {"status/flow.json", "status/releases.json", "status/page.json"} <= set(out["written"])
    assert out["numbered"] == ["P-1"]
    assert read(p, "releases.json")["releases"][0]["number"] == "P-1"


def test_status_rebuild_writes_them_after_the_others_and_before_page(p, monkeypatch):
    order = []
    real = records.write_json_if_changed

    def spy(path, data, ctx):
        order.append(Path(path).stem)
        return real(path, data, ctx)

    monkeypatch.setattr(records, "write_json_if_changed", spy)
    rebuild(p)
    assert [s for s in order if s in ORDER] == list(ORDER)


def test_an_unchanged_rebuild_rewrites_neither(p):
    rebuild(p)
    stamps = {n: os.stat(p.root / "status" / f"{n}.json").st_mtime_ns for n in ("flow", "releases")}
    out = rebuild(p)  # the same clock: flow's waits are measured from it
    assert {"status/flow.json", "status/releases.json"} <= set(out["unchanged"])
    assert "numbered" not in out
    assert {n: os.stat(p.root / "status" / f"{n}.json").st_mtime_ns for n in ("flow", "releases")} == stamps
    assert read(p, "releases.json")["written_at"] == NOW.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_only_one_part(p):
    out = rebuild(p, only=["releases"])
    assert out["written"] == ["status/releases.json"]
    assert not (p.root / "status" / "flow.json").exists()


def test_a_release_keeps_its_number_across_rebuilds(p):
    rebuild(p)
    p.effect(1, key={"repo": "app", "pr": 43, "head_commit": "1a2b3c4"},
             evidence={"deploy": "dpl-2", "url": "https://example.invalid/pr/43"})
    out = rebuild(p, now=NOW + timedelta(minutes=5))
    assert out["numbered"] == ["P-2"]
    assert [r["number"] for r in read(p, "releases.json")["releases"]] == ["P-2", "P-1"]
