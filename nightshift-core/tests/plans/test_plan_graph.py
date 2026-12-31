"""core-follow-ups T5: plan graph writes a plan's Graph section from its task table (acceptance check 7)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import ns  # noqa: E402
from nslib import plans  # noqa: E402

HEAD = "| id | title | kind | touches | depends | checks | size |\n|---|---|---|---|---|---|---|\n"
ENVELOPE = ("## Envelope\n\n| threads_at_once | threads_in_total | review_rounds | deadline |\n"
            "|---|---|---|---|\n| 2 | 3 | 2 | 1d |\n")


def plan_text(rows: str, graph: str = "## Graph\n\nWritten by hand.\n\n") -> str:
    return f"---\nplan: made-up\nversion: 1\n---\n\n## Tasks\n\n{HEAD}{rows}\n{graph}{ENVELOPE}"


def row(tid, touches="", depends="", size="M", kind="build"):
    return f"| {tid} | Do {tid} | {kind} | {touches} | {depends} | made-up check passes | {size} |\n"


def graph(tmp_path, capsys, text, *extra, name="work-plan.md"):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    code = ns.main(["--root", str(tmp_path / "nightshift"), "--role", "lead", "plan", "graph", "--plan", str(path),
                    *extra])
    return code, json.loads(capsys.readouterr().out), path


def check_waves(text, waves):
    """Every task after its depends, and no two tasks in a wave sharing a touched path."""
    rows = {r["id"]: r for r in plans.read_task_table(text)}
    at = {t: i for i, w in enumerate(waves) for t in w}
    for t, r in rows.items():
        for d in plans._entries(r["depends"]):
            if d in rows:
                assert at[d] < at[t], (d, t)
    for w in waves:
        for i, a in enumerate(w):
            for b in w[i + 1:]:
                assert not plans._share(rows[a], rows[b]), (a, b)


def test_a_chain_is_one_task_per_wave(tmp_path, capsys):
    text = plan_text(row("T1", "a.py") + row("T2", "b.py", "T1") + row("T3", "c.py", "T2", size="S"))
    code, out, _ = graph(tmp_path, capsys, text)
    assert code == 0, out
    assert out["waves"] == [["T1"], ["T2"], ["T3"]]
    assert out["runs"] == {"T1": "worker", "T2": "worker", "T3": "subagent"}
    assert "- Wave 1: T1 (M, worker).\n- Wave 2: T2 (M, worker).\n- Wave 3: T3 (S, subagent).\n" in out["graph"]
    assert "Integration" not in out["graph"]
    assert out["written"] is False


def test_parallel_build_tasks_share_a_wave_and_end_in_an_integration_line(tmp_path, capsys):
    text = plan_text(row("T1", "a.py") + row("T2", "b.py", "T1") + row("T3", "c.py", "T1", size="S")
                     + row("T4", "", "T2; T3", size="S", kind="review"))
    code, out, _ = graph(tmp_path, capsys, text)
    assert code == 0, out
    assert out["waves"] == [["T1"], ["T2", "T3"], ["T4"]]
    lines = out["graph"].splitlines()
    i = lines.index("- Wave 2, in parallel: T2 (M, worker) and T3 (S, subagent).")
    assert lines[i + 1] == "- Integration after wave 2: T2 and T3 merged together and reviewed as a whole, before wave 3."
    assert lines[i + 2] == "- Wave 3: T4 (S, subagent)."
    check_waves(text, out["waves"])


def test_parallel_tasks_that_are_not_builds_have_no_integration_line(tmp_path, capsys):
    text = plan_text(row("T1", "a.md", kind="doc") + row("T2", "b.md", kind="doc"))
    code, out, _ = graph(tmp_path, capsys, text)
    assert code == 0 and out["waves"] == [["T1", "T2"]]
    assert "Integration" not in out["graph"]


def test_the_last_parallel_wave_integrates_before_the_plan_closes(tmp_path, capsys):
    code, out, _ = graph(tmp_path, capsys, plan_text(row("T1", "a.py") + row("T2", "b.py")))
    assert code == 0
    assert "- Integration after wave 1: T1 and T2 merged together and reviewed as a whole, before the plan closes." \
        in out["graph"]


def test_two_tasks_sharing_a_file_never_share_a_wave(tmp_path, capsys):
    text = plan_text(row("T1", "docs/cli.md; a.py") + row("T2", "b.py") + row("T3", "docs/*.md")
                     + row("T4", "repo:docs/cli.md") + row("T5", "other:b.py"))
    code, out, _ = graph(tmp_path, capsys, text)
    assert code == 0, out
    # T3 overlaps T1 by a glob; T4 names a place, T1's bare path is in any place; T5 shares b.py with T2.
    assert out["waves"] == [["T1", "T2"], ["T3", "T5"], ["T4"]]
    check_waves(text, out["waves"])


def test_a_depends_outside_the_plan_shows_as_after(tmp_path, capsys):
    code, out, _ = graph(tmp_path, capsys, plan_text(row("T1", "a.py", "website:pricing-live; decision:D2")))
    assert code == 0
    assert "- Wave 1: T1 (M, worker; after website:pricing-live, decision:D2)." in out["graph"]


def test_the_plans_in_this_repo_give_valid_waves(capsys):
    """The repo's own plans, read only."""
    found = sorted((CORE.parent / "docs" / "plans").glob("*/work-plan.md"))
    if not found:
        pytest.skip("no plans in this checkout")
    for path in found:
        text = path.read_text()
        if plans.read_task_table(text) is None:
            continue
        code = ns.main(["--root", "/nonexistent-nightshift", "plan", "graph", "--plan", str(path)])
        out = json.loads(capsys.readouterr().out)
        assert code == 0, (path, out)
        check_waves(text, out["waves"])
        assert path.read_text() == text  # without --write nothing is written


def test_write_replaces_only_the_graph_section(tmp_path, capsys):
    text = plan_text(row("T1", "a.py") + row("T2", "b.py", "T1"))
    code, out, path = graph(tmp_path, capsys, text, "--write")
    assert code == 0 and out["written"] is True
    new = path.read_text()
    assert "Written by hand." not in new
    assert new == text.replace("## Graph\n\nWritten by hand.\n", out["graph"])
    assert plans.GRAPH_NOTE in new
    code, again, _ = graph(tmp_path, capsys, new, "--write")
    assert code == 0 and again["written"] is False and path.read_text() == new


def test_write_adds_a_missing_graph_before_the_envelope(tmp_path, capsys):
    text = plan_text(row("T1", "a.py"), graph="")
    code, out, path = graph(tmp_path, capsys, text, "--write")
    assert code == 0 and out["written"]
    new = path.read_text()
    assert new.index("## Graph") < new.index("## Envelope")
    assert new.index("## Tasks") < new.index("## Graph")


def test_write_refuses_a_frozen_copy(tmp_path, capsys):
    text = plan_text(row("T1", "a.py"))
    code, out, path = graph(tmp_path, capsys, text, "--write", name="plans/made-up/v1/work-plan.md")
    assert code == 3 and out["error"]["code"] == "refused"
    assert path.read_text() == text
    code, out, _ = graph(tmp_path, capsys, text, name="plans/made-up/v1/work-plan.md")
    assert code == 0  # reading a frozen copy is fine


def _git(cwd, *argv):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=Made Up", "-c", "user.email=made-up@example.invalid",
                    *argv], check=True, capture_output=True)


def test_write_refuses_a_plan_merged_on_the_base(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "base")
    text = plan_text(row("T1", "a.py"))
    (repo / "docs").mkdir()
    (repo / "docs" / "work-plan.md").write_text(text)
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "a made-up plan")
    code, out, _ = graph(tmp_path, capsys, text, "--write", "--base", "base", name="repo/docs/work-plan.md")
    assert code == 3 and "merged" in out["error"]["message"]
    _git(repo, "checkout", "-q", "-b", "draft")
    code, out, _ = graph(tmp_path, capsys, text, "--write", "--base", "base", name="repo/docs/other-plan.md")
    assert code == 0 and out["written"]  # a draft not yet on the base is written
    code, out, _ = graph(tmp_path, capsys, text, "--write", "--base", "no-such-ref", name="repo/docs/other-plan.md")
    assert code == 2


def test_errors(tmp_path, capsys):
    code, out, _ = graph(tmp_path, capsys, "# no table\n")
    assert code == 1
    code, out, _ = graph(tmp_path, capsys, plan_text(row("T1", "a.py", "T2") + row("T2", "b.py", "T1")))
    assert code == 1 and "loop" in out["error"]["message"]
    code = ns.main(["--root", str(tmp_path), "plan", "graph", "--plan", str(tmp_path / "missing.md")])
    assert code == 4
    capsys.readouterr()


def test_plan_graph_no_longer_exits_9(tmp_path, capsys):
    code, out, _ = graph(tmp_path, capsys, plan_text(row("T1", "a.py")))
    assert code == 0 and out["ok"] is True
    code = ns.main(["plan", "frobnicate"])
    assert code == 2
    capsys.readouterr()
