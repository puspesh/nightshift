"""The steward's rules check (plan approval-rules v2, T4, acceptance check 5).

Three findings, each read from the ledger: an approval under a rule that wasn't in force or had expired
at the approval's time; a bad outcome on a plan approved under a rule that is still active; and a
sampled approval with no request raised for it. The check only reports. Events are written as files,
the way the commands write them, so the check is tested on its own.
"""
import pytest

from steward_support import NOW, ctx

from nslib import records, steward

RULE = "AR-1"
PLAN = "launch/v1"
REQ = "dev-lead-20261229T090000Z-rq01"
APPROVAL = "orchestrator-20261229T100000Z-ap01"
INTENT = "dev-lead-20261229T110000Z-in01"
HASH = "c" * 64


class Ledger:
    def __init__(self, root):
        self.root, self.n = root, 0

    def event(self, kind, at, eid=None, **fields):
        self.n += 1
        eid = eid or f"orchestrator-{at.replace('-', '').replace(':', '')}-e{self.n:03d}"
        d = self.root / "ledger" / at[:7]
        d.mkdir(parents=True, exist_ok=True)
        body = {"skill": "0.1.0", "written_at": at, "id": eid, "kind": kind, "role": fields.pop("role", "orchestrator"),
                "factory": fields.pop("factory", "dev"), "source": fields.pop("source", "file:x.md"),
                "hash": HASH, "policy_hash": "a" * 64, **fields}
        (d / f"{eid}.md").write_text(records.join_front_matter(body, ""))
        return eid

    def rule(self, action, at, rule=RULE):
        return self.event("rule", at, rule=rule, action=action, factory=None,
                          change="orchestrator-20261228T090000Z-ch01")

    def approval(self, at="2026-12-29T10:00:00Z", eid=APPROVAL, rule=RULE, sampled=False, request=REQ):
        return self.event("approval", at, eid=eid, approved_by=rule, request=request, sampled=sampled,
                          conditions=[], hashes=[], **{"for": "plan"})

    def request(self, rid=REQ, **fields):
        d = self.root / "requests"
        d.mkdir(exist_ok=True)
        f = {"skill": "0.1.0", "written_at": "2026-12-29T09:00:00Z", "id": rid, "role": "dev-lead",
             "kind": "approval", "factory": "dev", "plan": PLAN, **{"for": "plan"}, **fields}
        (d / f"{rid}.md").write_text(records.join_front_matter(f, ""))

    def run_record(self, ledger_events=(), timeline=()):
        d = self.root / "factories" / "dev" / "runs" / "2026-12"
        d.mkdir(parents=True, exist_ok=True)
        f = {"skill": "0.1.0", "written_at": "2026-12-29T12:00:00Z", "id": "dev-lead-20261229T120000Z-rn01",
             "factory": "dev", "plan": PLAN, "trigger": "request", "timeline": list(timeline),
             "ledger_events": list(ledger_events), "result": "done"}
        (d / "dev-lead-20261229T120000Z-rn01.md").write_text(records.join_front_matter(f, ""))

    def rule_file(self, expires="2027-06-30", status="active"):
        d = self.root / "rules"
        d.mkdir(exist_ok=True)
        f = {"skill": "0.1.0", "written_at": "2026-12-28T09:00:00Z", "id": RULE, "covers": "small plans",
             "factories": ["dev"], "when": {"max_size": "S"}, "reviewer": "fresh_different_model", "sample": 5,
             "expires": expires, "status": status}
        (d / f"{RULE}.md").write_text(records.join_front_matter(f, ""))


@pytest.fixture
def led(project):
    lg = Ledger(project)
    lg.rule_file()
    lg.rule("added", "2026-12-28T09:30:00Z")
    lg.request()
    return lg


def run(root):
    checks, flags, _ = steward.run_checks(ctx(root), ["rules"])
    assert [c["check"] for c in checks] == ["rules"]
    return checks[0], flags


def whats(flags):
    return [f["what"] for f in flags]


def test_no_approval_under_a_rule_passes(project):
    entry, flags = run(project)
    assert (entry["result"], flags) == ("pass", [])


def test_a_good_approval_under_an_active_rule_passes(led):
    led.approval()
    led.run_record()
    entry, flags = run(led.root)
    assert (entry["result"], flags) == ("pass", []), flags


def test_rules_is_a_named_check():
    assert "rules" in steward.CHECKS and steward.RUNNERS["rules"] is steward.check_rules


# ------------------------------------------------------------- finding 1: not in force at the time


@pytest.mark.parametrize("action", ["suspended", "revoked"])
def test_an_approval_after_the_rule_was_suspended_or_revoked(led, action):
    ev = led.rule(action, "2026-12-29T08:00:00Z")
    led.approval()
    _, flags = run(led.root)
    assert whats(flags) == [f"approval {APPROVAL} under {RULE}, which wasn't in force at the time"]
    assert ev in flags[0]["evidence"] and flags[0]["factory"] == "dev"


def test_the_ledger_order_counts_not_the_files_status(led):
    """Suspended before the approval, put back after it: the file says active, the approval still flags."""
    led.rule("suspended", "2026-12-29T08:00:00Z")
    led.approval()
    led.event("rule", "2026-12-29T15:00:00Z", rule=RULE, action="changed", factory=None,
              change="orchestrator-20261229T150000Z-ch02")
    _, flags = run(led.root)
    assert whats(flags) == [f"approval {APPROVAL} under {RULE}, which wasn't in force at the time"]


def test_a_suspension_after_the_approval_doesnt_make_it_wrong(led):
    led.approval()
    led.rule("suspended", "2026-12-29T18:00:00Z")
    led.event("answer", "2026-12-29T19:00:00Z", request="r", answer="rejected")
    _, flags = run(led.root)
    assert flags == []


def test_an_approval_before_any_rule_event(project):
    lg = Ledger(project)
    lg.rule_file()
    lg.request()
    lg.approval()
    lg.rule("added", "2026-12-29T12:00:00Z")
    _, flags = run(project)
    assert whats(flags) == [f"approval {APPROVAL} under {RULE}, which wasn't in force at the time"]
    assert "no rule event for AR-1 before" in flags[0]["evidence"]


def test_an_approval_after_the_rule_expired(led):
    led.rule_file(expires="2026-12-28")
    led.approval()
    _, flags = run(led.root)
    assert whats(flags) == [f"approval {APPROVAL} under {RULE} after the rule expired on 2026-12-28"]
    assert APPROVAL in flags[0]["evidence"]


def test_an_expiry_on_the_approvals_own_day_is_still_in_force(led):
    led.rule_file(expires="2026-12-29")
    led.approval()
    _, flags = run(led.root)
    assert flags == []


def test_a_missing_rule_file_is_a_finding(led):
    (led.root / "rules" / f"{RULE}.md").unlink()
    led.approval()
    _, flags = run(led.root)
    assert whats(flags) == [f"approval {APPROVAL} under {RULE}, whose expiry can't be read"]


# ------------------------------------------------------------- finding 2: a bad outcome, rule still active


def done_effect(led, at="2026-12-29T11:00:00Z", effect_type="merge_code_pr", intent=INTENT, key=None, evidence=None):
    led.event("intent", at, eid=intent, role="dev-lead", effect_type=effect_type,
              key_fields=key or {"repo": "app", "pr": 7}, approval=APPROVAL)
    led.event("done", at.replace(":00Z", ":30Z"), role="dev-lead", effect_type=effect_type, effect_id=intent,
              evidence=evidence or {"merge_commit": "abc1234", "deploy": "dpl-7"})
    return intent


def outcome_flags(flags):
    return [f for f in flags if "still active after a bad outcome" in f["what"]]


def test_a_failed_check_on_one_of_its_effects(led):
    led.approval()
    done_effect(led)
    led.run_record(ledger_events=[INTENT])
    failed = led.event("failed", "2026-12-29T13:00:00Z", role="code-reviewer", effect_id=INTENT,
                       effect_type="merge_code_pr", evidence={"note": "acceptance check 2 fails"})
    _, flags = run(led.root)
    [f] = outcome_flags(flags)
    assert f["what"].startswith(f"{RULE} is still active after a bad outcome on plan {PLAN} it approved: ")
    assert f"failed check {failed} on its effect {INTENT}" in f["what"]
    assert f["what"].endswith("The orchestrator suspends it (rule suspend)")
    assert APPROVAL in f["evidence"] and f["factory"] == "dev"


def test_a_failed_check_on_another_plans_effect_is_not_one(led):
    led.approval()
    done_effect(led)
    led.run_record(ledger_events=[])
    led.event("failed", "2026-12-29T13:00:00Z", effect_id=INTENT, effect_type="merge_code_pr")
    _, flags = run(led.root)
    assert flags == []


def stage(task, at):
    return {"at": at, "stage": "review", "task": task, "note": "to review"}


def test_more_than_two_review_rounds_on_a_task(led):
    led.approval()
    led.run_record(timeline=[stage(f"{PLAN}/T1", f"2026-12-29T1{i}:00:00Z") for i in range(3)]
                   + [stage(f"{PLAN}/T2", "2026-12-29T12:00:00Z"), stage(f"{PLAN}/T2", "2026-12-29T13:00:00Z")]
                   + [stage("other/v1/T1", f"2026-12-29T1{i}:30:00Z") for i in range(3)])
    _, flags = run(led.root)
    [f] = outcome_flags(flags)
    assert f"3 review rounds on task {PLAN}/T1" in f["what"]
    assert "T2" not in f["what"] and "other/" not in f["what"]


def test_a_rollback_of_one_of_its_releases(led, monkeypatch):
    registry = {"merge_code_pr": {"release_kind": "deploy"}, "rollback_site": {"release_kind": "rollback"}}
    monkeypatch.setattr(steward_effective(), "effective", lambda root, factory: ({"effects": registry}, "h"),
                        raising=False)
    led.approval()
    done_effect(led)
    led.run_record(ledger_events=[INTENT])
    rb = done_effect(led, at="2026-12-29T14:00:00Z", effect_type="rollback_site",
                     intent="dev-lead-20261229T140000Z-in02", key={"target": "site", "deploy": "dpl-7"},
                     evidence={"rollback": "dpl-6"})
    other = done_effect(led, at="2026-12-29T15:00:00Z", effect_type="rollback_site",
                        intent="dev-lead-20261229T150000Z-in03", key={"target": "site", "deploy": "dpl-3"},
                        evidence={"rollback": "dpl-2"})
    _, flags = run(led.root)
    [f] = outcome_flags(flags)
    assert f"rollback {rb} of its release dpl-7" in f["what"] and other not in f["what"]


def steward_effective():
    import nslib
    return nslib.effective


@pytest.mark.parametrize("answer,overturned", [("rejected", True), ("rejected: the copy was wrong", True),
                                               ("ok", False), ("rejectedish", False)])
def test_the_owner_overturning_its_approval(led, answer, overturned):
    led.approval(sampled=True)
    led.request("orchestrator-20261229T100500Z-rq02", kind="fyi", plan=None, evidence={"approval": APPROVAL})
    ans = led.event("answer", "2026-12-29T16:00:00Z", request="orchestrator-20261229T100500Z-rq02", answer=answer)
    _, flags = run(led.root)
    found = outcome_flags(flags)
    if overturned:
        assert len(found) == 1
        assert f"the owner rejected its sample request orchestrator-20261229T100500Z-rq02 ({ans})" in found[0]["what"]
    else:
        assert found == []


def test_a_sample_request_with_no_answer_is_not_an_overturn(led):
    led.approval(sampled=True)
    led.request("orchestrator-20261229T100500Z-rq02", kind="fyi", plan=None, evidence=[APPROVAL])
    _, flags = run(led.root)
    assert flags == []


def test_a_bad_outcome_under_a_rule_already_suspended_is_not_reported(led):
    led.approval()
    done_effect(led)
    led.run_record(ledger_events=[INTENT])
    led.event("failed", "2026-12-29T13:00:00Z", effect_id=INTENT, effect_type="merge_code_pr")
    led.rule("suspended", "2026-12-29T14:00:00Z")
    _, flags = run(led.root)
    assert flags == []


def test_an_unreadable_request_is_a_finding_not_silence(led):
    led.approval(request="dev-lead-20261229T090000Z-rq99")
    _, flags = run(led.root)
    assert whats(flags) == [f"approval {APPROVAL} under {RULE}: its request can't be read"]


# ------------------------------------------------------------- finding 3: a sample with no request


def test_a_sampled_approval_with_no_request(led):
    led.approval(sampled=True)
    led.request("orchestrator-20261229T100500Z-rq02", kind="fyi", plan=None,
                evidence={"approval": "orchestrator-20261229T090000Z-ap99"})  # names another approval
    _, flags = run(led.root)
    assert whats(flags) == [f"sampled approval {APPROVAL} under {RULE} has no request raised for it"]
    assert APPROVAL in flags[0]["evidence"]


def test_an_unsampled_approval_needs_no_request(led):
    led.approval(sampled=False)
    _, flags = run(led.root)
    assert flags == []


# ------------------------------------------------------------- it only reports


def test_the_check_changes_nothing(led):
    led.rule("suspended", "2026-12-29T08:00:00Z")
    led.approval(sampled=True)
    before = {p: p.read_bytes() for p in led.root.rglob("*") if p.is_file()}
    run(led.root)
    assert {p: p.read_bytes() for p in led.root.rglob("*") if p.is_file()} == before
