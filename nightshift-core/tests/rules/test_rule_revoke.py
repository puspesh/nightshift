"""rule revoke (plan approval-rules v3, T3): the revoke half of acceptance check 4, and D3.

The owner's own word to revoke applies at once: the orchestrator runs ``rule revoke`` citing the owner's
card or message, the rule's status becomes ``revoked``, a ``rule`` event (action ``revoked``, factory
null) is written, and later rule checks and approvals under it are refused. Any other role, another
source kind or a rule already revoked exits 3. ``ledger append`` refuses kind ``rule`` (D3). The project
is the one test_rules.py builds; every value is made up.
"""

from __future__ import annotations

import pytest

from test_rules import RULE, Project
from nslib import hashing, ledger, records

OWNER = "message:cmsg_01OwnerRevokes"


@pytest.fixture
def project(ns_root, capsys):
    return Project(ns_root, capsys)


def revoke(p, role="orchestrator", source=OWNER, reason="the owner wants every plan on a card again"):
    return p.run("rule", "revoke", "--rule", "AR-1", "--source", source, "--reason", reason, role=role)


def test_revoke_applies_at_once(project):
    assert project.check()[0] == 0
    code, out = revoke(project)
    assert code == 0, out
    assert out["rule"] == "AR-1" and out["status"] == "revoked"
    path = project.root / "rules" / "AR-1.md"
    fields, _ = records.read(path)
    assert fields["status"] == "revoked" and fields["covers"] == RULE["covers"]
    ev = [e for e in ledger.events(project.root, kind="rule")][-1]
    assert ev["id"] == out["event"] and ev["role"] == "orchestrator" and ev["factory"] is None
    assert (ev["rule"], ev["action"], ev["reason"]) == ("AR-1", "revoked", "the owner wants every plan on a card again")
    assert ev["source"] == {"kind": "message", "id": "cmsg_01OwnerRevokes"}
    assert ev["hash"] == hashing.digest(path.read_text())
    code, out = project.check()
    assert code == 3 and "revoked" in out["error"]["message"], out


def test_a_card_source_works_too(project):
    code, out = revoke(project, source="card:dec_01ExampleRevoke")
    assert code == 0, out


def test_a_suspended_rule_can_be_revoked(project):
    assert project.run("rule", "suspend", "--rule", "AR-1", "--reason", "a bad outcome",
                       "--source", "ledger:orchestrator-20261230T095000Z-f1x1")[0] == 0
    code, out = revoke(project)
    assert code == 0, out
    assert records.read(project.root / "rules" / "AR-1.md")[0]["status"] == "revoked"


@pytest.mark.parametrize("role", ["acme-lead", "reviewer-1", "steward", "coder-1"])
def test_only_the_orchestrator(project, role):
    code, out = revoke(project, role=role)
    assert code == 3, out
    assert records.read(project.root / "rules" / "AR-1.md")[0]["status"] == "active"


@pytest.mark.parametrize("source", ["ledger:orchestrator-20261230T095000Z-f1x1", "file:rules/AR-1.md",
                                    "pr:7@" + "9" * 40, "url:https://example.invalid/revoke"])
def test_only_the_owners_card_or_message(project, source):
    code, out = revoke(project, source=source)
    assert code == 3 and "card or message" in out["error"]["message"], out
    assert records.read(project.root / "rules" / "AR-1.md")[0]["status"] == "active"
    assert all(e.get("action") != "revoked" for e in ledger.events(project.root, kind="rule"))


def test_a_rule_already_revoked_exits_3(project):
    assert revoke(project)[0] == 0
    events = ledger.events(project.root, kind="rule")
    code, out = revoke(project)
    assert code == 3 and "already revoked" in out["error"]["message"], out
    assert ledger.events(project.root, kind="rule") == events


def test_needs_a_reason_and_a_rule_that_exists(project):
    assert revoke(project, reason=" ")[0] == 2
    code, out = project.run("rule", "revoke", "--rule", "AR-9", "--source", OWNER, "--reason", "x")
    assert code == 4, out


def test_ledger_append_refuses_kind_rule(project):
    for role in ("orchestrator", "steward", "acme-lead"):
        code, out = project.run("ledger", "append", "rule", "--source", OWNER, "--hash", "a" * 64,
                                "--set", "rule=AR-1", "--set", "action=revoked", "--set", "reason=x", role=role)
        assert code == 3 and "rule events" in out["error"]["message"], (role, out)
