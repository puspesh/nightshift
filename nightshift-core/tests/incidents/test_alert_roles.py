"""The alert path in the role files, and tools.json's triage lines (plan incidents v1, T4): acceptance check 4.

The role files are read as text; tools.json is built by ``status rebuild`` in a made-up project set up
through the change path (tests/apply), with factory dev and its lead. Everything here is made up.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "apply"))

from apply_helpers import (NOW, approve, block, drive, make_type, nightshift_yaml, ok,  # noqa: E402
                           validate, write)
from nslib import records  # noqa: E402

CORE = HERE.parents[1]
SKILL = CORE / "skill" / "nightshift-core"
ORCH = (SKILL / "roles" / "orchestrator.md").read_text()
LEAD = (SKILL / "roles" / "lead.md").read_text()
TRIAGE = (SKILL / "roles" / "triage.md").read_text()
CLI = (CORE / "docs" / "cli.md").read_text()
OUTAGE = "dev-site:inc-4471"
LINE = f"triage: dev urgent {OUTAGE} down since 2026-12-30T09:58:00Z"
TEST_LINE = "triage: dev normal dev-site:test-0101 down since 2026-12-30T09:59:00Z test"
STATUS = {"state": "running", "reason": "on call", "current_task": None, "taken": [], "plans": [], "tasks": [],
          "last_runs": [], "goals": [], "pending_checks": [], "open_requests": []}


def section(text, heading):
    start = text.index(heading)
    nxt = re.search(r"^###? ", text[start + len(heading):], re.M)
    return text[start:start + len(heading) + (nxt.start() if nxt else len(text))]


# ---- the role files -------------------------------------------------------------------------------------


def test_orchestrator_describes_the_alert_path():
    alerts = section(ORCH, "### Alerts")
    assert "triage take" in alerts and "message_coordinator" in alerts and "project chat" in alerts
    assert "2 minutes" in alerts and "replacement.md" in alerts  # the reminder, and the replacement on no take
    assert "5 minutes" in alerts and "still-down repeat" in alerts and "filed: false" in alerts  # the fallback
    assert "paused" in alerts and "null" in alerts  # filed without waking
    assert "`now` notice" in alerts  # a replacement that also doesn't take it


def test_the_alert_tasks_prompt_carries_the_steps_and_format():
    alerts = section(ORCH, "### Alerts")
    setup = alerts[alerts.index("**Setting up the alert task.**"):]
    assert "no project files" in setup and "in full" in setup and 'docs/cli.md, "triage"' in setup
    for part in ("three line forms", "never urgent", "message_coordinator", "project chat", "end"):
        assert part in setup, part
    # The format it copies is the one triage line writes and triage take parses, written once in cli.md.
    for form in ("triage: <factory> <severity> <key> down since <time>[ test]",
                 "triage: <factory> <severity> <key> still-down since <time>[ repeat <n>][ test]",
                 "triage: <factory> <severity> <key> deploy <state>[ test]"):
        assert form in CLI and form not in ORCH


def test_the_reminder_rule_is_written_once():
    # replacement.md holds the rule; orchestrator.md says when to set it and cites it, and triage.md has none.
    assert ORCH.count("replacement.md") >= 2 and "2 minutes" not in TRIAGE
    assert len(re.findall(r"set a reminder for 2 minutes", ORCH)) == 1


def test_lead_describes_taking_and_closing_an_incident():
    take = LEAD[LEAD.index("**An urgent alert**"):]
    take = take[:take.index("\n- ", 1)]
    for part in ("incident open", "incident add --still-down", "incident add --logs", "incident close",
                 "recovered", "fixed-by-pr", "rolled-back", 'docs/cli.md, "incident"', "lead number", "test: true"):
        assert part in take, part
    for cmd in ("`incident open --factory F --key K --intake ID --lead-number N`", "`incident add --factory F",
                "`incident close --factory F"):
        assert cmd in CLI


# ---- tools.json: triage and last_alert_test -------------------------------------------------------------


@pytest.fixture
def root(tmp_path):
    files = tmp_path / "project-files"
    files.mkdir()
    root = files / "nightshift"
    body = write(tmp_path / "init.md", {"short": "Set up nightshift"}, block("nightshift.yaml", nightshift_yaml()))
    out = ok(root, "orchestrator", "init", "--from", body)
    validate(root, out["change"])
    approve(root, out["change"], out["hash"])
    drive(root, out["change"])
    tdir = make_type(tmp_path / "master" / "types" / "devtype")
    req = write(tmp_path / "new-dev.md", {"command": "/factory new devtype", "short": "New dev", "type_from": str(tdir),
                                          "type_source": {"repo": "example-owner/example-master", "commit": "0123abc"}},
                block("factories/dev/factory.yaml", "factory: dev\n"))
    out = ok(root, "orchestrator", "change", "propose", "--factory", "dev", "--from", req)
    validate(root, out["id"])
    approve(root, out["id"], out["hash"])
    drive(root, out["id"], factory="dev")
    status = tmp_path / "status.json"
    status.write_text(json.dumps(STATUS))
    ok(root, "lead", "status", "write", "--factory", "dev", "--lead-number", lead_number(root), "--from", status)
    return root


def lead_number(root):
    return next(a for a in records.load_agents(root) if a["role"] == "lead")["lead_number"]


def tools(root, now):
    ok(root, "orchestrator", "status", "rebuild", "--only", "tools", now=now)
    return json.loads((root / "status" / "tools.json").read_text())


def test_no_event_items_leaves_them_out(root):
    data = tools(root, NOW)
    assert "triage" not in data and "last_alert_test" not in data


def test_rebuild_fills_triage_and_the_alert_test(root):
    real = ok(root, "orchestrator", "triage", "take", LINE)["intake"]
    data = tools(root, "2026-12-30T10:01:00Z")
    assert data["triage"] == {"running": 1, "run_today": 1} and "last_alert_test" not in data
    ok(root, "orchestrator", "triage", "take", f"triage: dev urgent {OUTAGE} still-down since "
       "2026-12-30T09:58:00Z repeat 1")  # a repeat files nothing new
    assert tools(root, "2026-12-30T10:02:00Z")["triage"]["run_today"] == 1
    ok(root, "lead", "incident", "open", "--factory", "dev", "--key", OUTAGE, "--intake", real,
       "--lead-number", lead_number(root), now="2026-12-30T10:02:00Z")
    assert tools(root, "2026-12-30T10:03:00Z")["triage"] == {"running": 0, "run_today": 1}

    # The test alert: unknown inside 5 minutes, then failed with no take, then passed once taken.
    test = ok(root, "orchestrator", "triage", "take", TEST_LINE, now="2026-12-30T10:10:00Z")["intake"]
    data = tools(root, "2026-12-30T10:12:00Z")
    assert data["triage"] == {"running": 1, "run_today": 2} and "last_alert_test" not in data
    data = tools(root, "2026-12-30T10:15:00Z")
    assert data["last_alert_test"] == {"at": "2026-12-30T10:10:00Z", "result": "failed", "event": test}
    ok(root, "lead", "incident", "open", "--factory", "dev", "--key", "dev-site:test-0101", "--intake", test,
       "--lead-number", lead_number(root), now="2026-12-30T10:16:00Z")
    data = tools(root, "2026-12-30T10:17:00Z")
    assert data["last_alert_test"] == {"at": "2026-12-30T10:10:00Z", "result": "passed", "event": test}
    # The next day counts afresh, and the file still matches its schema.
    data = tools(root, "2026-12-31T10:00:00Z")
    assert data["triage"] == {"running": 0, "run_today": 0}
    assert records.missing_fields("tools", data) == [] and records.bad_values("tools", data) == []
