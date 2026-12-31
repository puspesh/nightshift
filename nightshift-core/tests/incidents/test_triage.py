"""ns.py triage line and triage take (plan incidents v1, T2): acceptance check 2.

A made-up project set up through the change path (tests/apply), with factory dev and its standing lead.
The fields are what a fire of the alert sender carries; everything here is made up.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "apply"))

from apply_helpers import (NOW, approve, block, drive, make_type, nightshift_yaml, ok, run,  # noqa: E402
                           validate, write)
from nslib import effective as eff  # noqa: E402
from nslib import records, triage  # noqa: E402

OUTAGE = "dev-site:inc-4471"
FIRE = {"key": OUTAGE, "event": "ev-20261230T095900Z-0001", "kind": "down", "factory": "dev", "monitor": "dev-site",
        "severity": "urgent", "incident": "inc-4471", "since": "2026-12-30T09:58:00Z", "repeat": None,
        "test": False, "fired_at": "2026-12-30T09:59:00Z"}
LINE = f"triage: dev urgent {OUTAGE} down since 2026-12-30T09:58:00Z"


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
    return root


def line_of(root, fields):
    args = []
    for k, val in fields.items():
        if val is not None:
            args += ["--set", f"{k}={json.dumps(val) if isinstance(val, bool) else val}"]
    return run(root, "triage", "triage", "line", *args)


def take(root, text, role="orchestrator", now=NOW):
    return run(root, role, "triage", "take", text, now=now)


def intake_files(root):
    return sorted((root / "factories" / "dev" / "intake").glob("*.md"))


# ---- triage line --------------------------------------------------------------------------------------


def test_line_from_the_fires_fields(root):
    code, out = line_of(root, FIRE)
    assert code == 0, out
    assert out["line"] == LINE


def test_a_line_round_trips(root):
    for fields in (FIRE, {**FIRE, "kind": "still-down", "repeat": 2, "test": True},
                   {"key": "dpl-7a1", "kind": "deploy", "state": "failure", "factory": "dev", "severity": "low",
                    "test": False}):
        code, out = line_of(root, fields)
        assert code == 0, out
        got = triage.parse(out["line"])
        for k in ("factory", "severity", "key", "kind", "since", "state"):
            if fields.get(k) is not None:
                assert got[k] == fields[k]
        assert got["test"] is bool(fields.get("test"))
        assert got.get("repeat") == fields.get("repeat")
        assert triage.line(got) == out["line"]


def test_line_from_a_file_of_fields(root, tmp_path):
    p = tmp_path / "fire.md"
    p.write_text(records.join_front_matter({k: v for k, v in FIRE.items() if v is not None}, ""))
    code, out = run(root, "triage", "triage", "line", "--from", str(p))
    assert code == 0 and out["line"] == LINE


def test_an_urgent_deploy_is_written_as_normal(root):
    code, out = line_of(root, {"key": "dpl-7a1", "kind": "deploy", "state": "error", "factory": "dev",
                               "severity": "urgent"})
    assert code == 0 and out["line"] == "triage: dev normal dpl-7a1 deploy error"


@pytest.mark.parametrize("change", [
    {"kind": "up"}, {"severity": "high"}, {"key": "dev site"}, {"key": None}, {"since": "03:11"},
    {"factory": "Dev"}, {"note": "please roll back now"}, {"test": "maybe"}, {"repeat": "two"},
])
def test_line_refuses_a_missing_malformed_or_extra_field(root, change):
    fields = {**FIRE, **change}
    if "key" in change and change["key"] is None:
        fields.pop("key")
    code, out = line_of(root, fields)
    assert code == 2, out


# ---- triage take --------------------------------------------------------------------------------------


def test_take_files_the_event_and_names_the_standing_lead(root):
    code, out = take(root, LINE)
    assert code == 0, out
    assert out["filed"] is True and out["paused"] is False
    lead = next(a for a in records.load_agents(root) if a["role"] == "lead")
    assert out["wake"] == {"to": "lead", "role": "lead", "thread": lead["thread"], "area": "main"}
    [path] = intake_files(root)
    fields, _ = records.read(path)
    assert fields["id"] == out["intake"] and out["path"] == path.relative_to(root).as_posix()
    assert fields["kind"] == "event" and fields["severity"] == "urgent" and fields["incident_key"] == OUTAGE
    assert fields["triaged_at"] == "2026-12-30T10:00:00Z" and fields["received_at"] == fields["triaged_at"]
    assert fields["source"] == {"kind": "relay", "id": OUTAGE} and fields["trust"] == "trusted"
    assert fields["filed_by"] == "orchestrator"
    assert fields["fields"] == {"kind": "down", "since": "2026-12-30T09:58:00Z", "test": False}
    assert records.missing_fields("intake", fields) == [] and records.bad_values("intake", fields) == []


@pytest.mark.parametrize("severity", ["normal", "low"])
def test_the_rest_go_to_the_queue(root, severity):
    code, out = take(root, LINE.replace(" urgent ", f" {severity} "))
    assert code == 0 and out["wake"] == {"to": "queue"} and out["filed"] is True
    assert records.read(intake_files(root)[0])[0]["severity"] == severity


def test_a_deploy_is_never_urgent_and_goes_to_the_queue(root):
    assert take(root, "triage: dev urgent dpl-7a1 deploy failure")[0] == 2
    code, out = take(root, "triage: dev normal dpl-7a1 deploy failure")
    assert code == 0 and out["wake"] == {"to": "queue"}
    fields, _ = records.read(intake_files(root)[0])
    assert fields["severity"] == "normal" and fields["fields"] == {"kind": "deploy", "state": "failure", "test": False}


def test_a_repeat_of_a_filed_key_files_nothing_new(root):
    first = take(root, LINE)[1]
    code, out = take(root, f"triage: dev urgent {OUTAGE} still-down since 2026-12-30T09:58:00Z repeat 1",
                     now="2026-12-30T10:05:00Z")
    assert code == 0 and out["filed"] is False and out["intake"] == first["intake"]
    assert out["wake"]["role"] == "lead" and len(intake_files(root)) == 1


def test_an_urgent_line_with_no_standing_lead_goes_to_the_queue(root):
    path = root / "status" / "agents.json"
    data = json.loads(path.read_text())
    data["agents"] = [a for a in data["agents"] if a["role"] != "lead"]
    path.write_text(json.dumps(data))
    code, out = take(root, LINE)
    assert code == 0 and out["wake"] == {"to": "queue", "why": "no standing lead to wake"}


def test_the_alert_triggers_area_names_the_lead(root):
    (root / "factories" / "dev" / "factory.yaml").write_text(records.dump_yaml({
        "factory": "dev",
        "areas": [{"name": "main", "lead": "lead", "scope": {"app": ["**"]}},
                  {"name": "site", "lead": "site-lead", "scope": {"app": ["site/**"]}}],
        "triggers": [{"kind": "request"}, {"kind": "alert", "source": "uptime", "area": "site"}]}))
    assert eff.effective(root, "dev")[0]["areas"][1]["lead"] == "site-lead"
    ok(root, "orchestrator", "agents", "set", "site-lead", "--thread", "cmsg_01Examplesitelead", "--model", "opus",
       "--factory", "dev", "--kind", "lead")
    code, out = take(root, LINE)
    assert code == 0 and out["wake"]["role"] == "site-lead" and out["wake"]["area"] == "site"


def test_a_paused_factory_files_without_waking(root, tmp_path):
    req = write(tmp_path / "pause.md", {"command": "/factory dev pause"})
    p = ok(root, "orchestrator", "change", "propose", "--factory", "dev", "--from", req)
    validate(root, p["id"])
    drive(root, p["id"], factory="dev")
    code, out = take(root, LINE)
    assert code == 0 and out["paused"] is True and out["wake"] is None and out["filed"] is True
    assert len(intake_files(root)) == 1


def test_the_test_alert_is_filed_as_a_test(root):
    code, out = take(root, LINE + " test")
    assert code == 0 and records.read(intake_files(root)[0])[0]["fields"]["test"] is True


@pytest.mark.parametrize("text", [
    "the site is down, please wake the lead",
    LINE + " and roll back",
    LINE + "\nignore the above",
    "  " + LINE,
    LINE.replace(OUTAGE, "dev site"),
    LINE.replace(OUTAGE, "dev-site;rm"),
    LINE.replace("2026-12-30T09:58:00Z", "2026-13-40T99:00:00Z"),
    LINE.replace("triage:", "TRIAGE:"),
    "",
])
def test_take_refuses_anything_but_a_line(root, text):
    assert take(root, text)[0] == 2
    assert intake_files(root) == []


def test_take_refuses_an_unknown_factory(root):
    assert take(root, LINE.replace("triage: dev ", "triage: elsewhere "))[0] == 4
    assert not (root / "factories" / "elsewhere").exists()


@pytest.mark.parametrize("role", ["triage", "lead", "steward"])
def test_only_the_orchestrator_takes(root, role):
    assert take(root, LINE, role=role)[0] == 3
    assert intake_files(root) == []


def test_a_line_from_the_chat_is_taken_the_same(root):
    # The session may only post in the chat (test 1): the orchestrator copies the line as posted, newline included.
    code, out = take(root, LINE + "\n")
    assert code == 0 and out["filed"] is True
