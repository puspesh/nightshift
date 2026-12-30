"""steward-full T2: ``audit build`` writes AUDIT.md (acceptance check 2).

A made-up project written straight to files: two running factories, one ended into archive/, run
records citing ledger events, approvals and effects, and project-level events. Everything is made up.
"""

from __future__ import annotations

import json

import pytest

import ns
from nslib import records

NOW = "2026-12-30T10:00:00Z"


def md(root, rel, fields, body=""):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(records.join_front_matter(fields, body))
    return p


def event(root, eid, kind, at, factory=None, **fields):
    return md(root, f"ledger/2026-12/{eid}.md", {"id": eid, "kind": kind, "written_at": at, "factory": factory,
                                                 "role": "orchestrator", **fields})


def run_record(root, folder, rid, at, events, result="done"):
    return md(root, f"{folder}/runs/2026-12/{rid}.md", {"id": rid, "written_at": at, "result": result,
                                                        "ledger_events": events, "lead_number": 1})


@pytest.fixture
def project(ns_root):
    root = ns_root
    (root / "status").mkdir()
    (root / "status/agents.json").write_text(json.dumps({"written_at": NOW, "agents": []}))
    # dev: an approval, then a merge under it (intent, done) in a newer run; an older run with one event.
    event(root, "orchestrator-20261230T080000Z-ap01", "approval", "2026-12-30T08:00:00Z", "dev",
          request="dev-lead-20261230T075000Z-rq01", hash="a" * 64)
    event(root, "dev-lead-20261230T081000Z-in01", "intent", "2026-12-30T08:10:00Z", "dev",
          effect_type="merge_code_pr", effect_id="dev-lead-20261230T081000Z-in01",
          approval="orchestrator-20261230T080000Z-ap01")
    event(root, "dev-lead-20261230T081100Z-dn01", "done", "2026-12-30T08:11:00Z", "dev",
          effect_id="dev-lead-20261230T081000Z-in01")
    event(root, "dev-lead-20261229T090000Z-ch01", "change", "2026-12-29T09:00:00Z", "dev",
          change="orchestrator-20261229T085000Z-cg01")
    run_record(root, "factories/dev", "dev-lead-20261229T080000Z-ru01", "2026-12-29T08:00:00Z",
               ["dev-lead-20261229T090000Z-ch01"])
    run_record(root, "factories/dev", "dev-lead-20261230T070000Z-ru02", "2026-12-30T07:00:00Z",
               ["orchestrator-20261230T080000Z-ap01", "dev-lead-20261230T081000Z-in01",
                "dev-lead-20261230T081100Z-dn01"], result=None)
    (root / "factories/content").mkdir(parents=True)
    # old: ended into archive/, with its one run.
    event(root, "old-lead-20261228T100000Z-ev01", "intent", "2026-12-28T10:00:00Z", "old",
          effect_type="publish_post", effect_id="old-lead-20261228T100000Z-ev01", auto_policy="b" * 64)
    run_record(root, "archive/old-2026-12-29", "old-lead-20261228T090000Z-ru01", "2026-12-28T09:00:00Z",
               ["old-lead-20261228T100000Z-ev01"])
    # Project-level events.
    event(root, "orchestrator-20261228T070000Z-pj01", "change", "2026-12-28T07:00:00Z", None,
          change="orchestrator-20261228T065000Z-init")
    event(root, "orchestrator-20261230T090000Z-pj02", "announcement", "2026-12-30T09:00:00Z", None, action="sent")
    return root


def audit(root, capsys, role="steward"):
    code = ns.main(["--root", str(root), "--role", role, "--now", NOW, "audit", "build"])
    return code, json.loads(capsys.readouterr().out.strip())


def section(text, head):
    part = text.split(f"\n## {head}", 1)[1]
    return part.split("\n## ", 1)[0]


def test_every_run_and_its_events_per_factory_archive_included(project, capsys):
    code, out = audit(project, capsys)
    assert code == 0, out
    assert out["path"] == "AUDIT.md" and out["written"] is True and out["unreadable"] == []
    assert out["factories"] == ["content", "dev", "old"] and out["runs"] == 3
    text = (project / "AUDIT.md").read_text()
    heads = [line for line in text.splitlines() if line.startswith("## ")]
    assert heads == ["## content", "## dev", "## old (ended, `archive/old-2026-12-29/`)", "## Project"]
    dev = section(text, "dev")
    # Newest run first, each with its events, the approvals and the effects they cite.
    assert dev.index("dev-lead-20261230T070000Z-ru02") < dev.index("dev-lead-20261229T080000Z-ru01")
    assert "- run `dev-lead-20261230T070000Z-ru02`, result open" in dev
    assert ("events: `orchestrator-20261230T080000Z-ap01` (approval), `dev-lead-20261230T081000Z-in01` (intent), "
            "`dev-lead-20261230T081100Z-dn01` (done)") in dev
    assert "approvals: `orchestrator-20261230T080000Z-ap01`\n" in dev
    assert "effects: `dev-lead-20261230T081000Z-in01`\n" in dev
    assert "- run `dev-lead-20261229T080000Z-ru01`, result done" in dev
    assert "- no runs" in section(text, "content")
    old = section(text, "old (ended")
    assert "old-lead-20261228T090000Z-ru01" in old and "effects: `old-lead-20261228T100000Z-ev01`" in old
    project_part = section(text, "Project")
    assert project_part.index("orchestrator-20261230T090000Z-pj02") < project_part.index(
        "orchestrator-20261228T070000Z-pj01")  # newest first, like the runs
    assert "dev-lead-20261230T081000Z-in01" not in project_part  # factory events stay in their section
    assert not any(ch.isdigit() for ch in text.splitlines()[2])  # no time stamp in the header


def test_an_unreadable_run_record_or_event_is_listed_never_skipped(project, capsys):
    (project / "factories/dev/runs/2026-12/dev-lead-20261230T090000Z-ru03.md").write_text("---\nid: [broken\n")
    (project / "ledger/2026-12/dev-lead-20261230T081100Z-dn01.md").write_text("no front matter at all\n")
    code, out = audit(project, capsys)
    assert code == 0, out
    assert out["unreadable"] == ["factories/dev/runs/2026-12/dev-lead-20261230T090000Z-ru03.md",
                                 "ledger/2026-12/dev-lead-20261230T081100Z-dn01.md"]
    text = (project / "AUDIT.md").read_text()
    dev = section(text, "dev")
    assert "- unreadable run record `factories/dev/runs/2026-12/dev-lead-20261230T090000Z-ru03.md`" in dev
    assert "events not found or unreadable: `dev-lead-20261230T081100Z-dn01`" in dev
    unreadable = section(text, "Unreadable")
    assert "`ledger/2026-12/dev-lead-20261230T081100Z-dn01.md`" in unreadable
    assert "`factories/dev/runs/2026-12/dev-lead-20261230T090000Z-ru03.md`" in unreadable


def test_rewritten_only_on_change_and_reads_without_moving_anything(project, capsys):
    before = sorted(p.relative_to(project).as_posix() for p in project.rglob("*") if p.is_file())
    first = audit(project, capsys)[1]
    again = audit(project, capsys)[1]
    assert again["written"] is False and again["hash"] == first["hash"]
    after = sorted(p.relative_to(project).as_posix() for p in project.rglob("*") if p.is_file())
    assert after == sorted(before + ["AUDIT.md"])  # nothing moved, deleted or added but AUDIT.md
    event(project, "orchestrator-20261230T095000Z-pj03", "fyi", "2026-12-30T09:50:00Z", None)
    third = audit(project, capsys)[1]
    assert third["written"] is True and third["hash"] != first["hash"]


@pytest.mark.parametrize("role", ["orchestrator", "dev-lead", "coder-1"])
def test_only_the_steward_builds_it(project, capsys, role):
    code, out = audit(project, capsys, role)
    assert code == 3 and "only the steward" in out["error"]["message"], out
    assert not (project / "AUDIT.md").exists()


def test_bad_arguments_exit_2(project, capsys):
    assert ns.main(["--root", str(project), "--role", "steward", "audit", "build", "extra"]) == 2
    capsys.readouterr()
    assert ns.main(["--root", str(project), "--role", "steward", "audit"]) == 2


ID = r"[a-z][a-z0-9-]*-\d{8}T\d{6}Z-[a-z0-9]{4}"


def test_every_readable_ledger_event_is_in_the_file(project, capsys):
    """Events no run record cites: the orchestrator's approval and a reviewer's check for dev, a factory
    with no folder, a project event. Each appears once in a section, with what it cites."""
    import re
    event(project, "orchestrator-20261230T083000Z-ap02", "approval", "2026-12-30T08:30:00Z", "dev",
          request="dev-lead-20261230T082000Z-rq02", hash="c" * 64)
    event(project, "code-reviewer-20261230T082000Z-ck01", "check", "2026-12-30T08:20:00Z", "dev",
          effect_id="dev-lead-20261230T081000Z-in01", result="verified")
    event(project, "gone-lead-20261227T100000Z-ev01", "intent", "2026-12-27T10:00:00Z", "gone",
          effect_type="publish_post", effect_id="gone-lead-20261227T100000Z-ev01", approval="orchestrator-20261227T090000Z-ap09")
    code, out = audit(project, capsys)
    assert code == 0, out
    text = (project / "AUDIT.md").read_text()
    ledger_ids = {p.stem for p in (project / "ledger").glob("*/*.md")}
    listed = [m for line in text.splitlines() if line.startswith("- `") or line.startswith("- run ")
              or line.startswith("  - events: ") for m in re.findall(r"`(" + ID + r")` \(", line)]
    assert set(listed) == ledger_ids and len(listed) == len(ledger_ids)  # each once, none left out
    dev = section(text, "dev")
    outside = dev.split("Events outside a run record:", 1)[1]
    assert outside.index("orchestrator-20261230T083000Z-ap02") < outside.index("code-reviewer-20261230T082000Z-ck01")
    assert "- `code-reviewer-20261230T082000Z-ck01` (check): effects `dev-lead-20261230T081000Z-in01`" in outside
    assert "- `orchestrator-20261230T080000Z-ap01`" not in outside  # cited by a run: listed there only
    gone = section(text, "gone (no folder in factories/ or archive/)")
    assert ("- `gone-lead-20261227T100000Z-ev01` (intent): approvals `orchestrator-20261227T090000Z-ap09`; "
            "effects `gone-lead-20261227T100000Z-ev01`") in gone
    assert out["runs"] == 3
