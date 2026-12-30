"""Moving an action to auto (plan steward-full, acceptance check 4).

After 10 verified runs in a row in 30 days with no undo, steward run writes one
propose-auto request. A never_auto action, a demotion, a declined proposal, and
a failed, unverifiable or pending check or an undo in the row each prevent or
reset it; a second run doesn't repeat it; and after the request the action is
still approval in the rules in force, with no change file.
"""
import json
from datetime import timedelta

import pytest

from steward_support import DEV, NOW, code_host, ctx, event, make_project

from nslib import auto, records, steward

FACTORY = "dev"
ACTION = "merge_code_pr"
TOPIC = f"propose auto: {FACTORY} {ACTION}"
ENTRY = {"through": {"role": "code_host"}, "verifiable": True, "undo": {"text": "Revert the merge."},
         "never_auto": False}


def config(**entry):
    cfg = json.loads(json.dumps(DEV))
    cfg["actions"] = {ACTION: "approval"}
    cfg["effects"] = {ACTION: {**ENTRY, **entry}}
    return cfg


@pytest.fixture
def setup(ns_root, monkeypatch):
    """make(**entry_fields, auto_after=..., actions=...) -> the project root, with its rules."""
    def make(auto_after=None, actions=None, **entry):
        cfg = config(**entry)
        if auto_after:
            cfg["auto_after"] = auto_after
        if actions:
            cfg["actions"] = actions
        make_project(ns_root, monkeypatch, {FACTORY: cfg})
        code_host(ns_root, [])
        return ns_root
    return make


def at(day, hour=7):
    """A time in December 2026, before NOW (30 Dec, 07:00)."""
    return f"2026-12-{day:02d}T{hour:02d}:00:00Z"


def effect(root, n, result, when, action=ACTION, key_fields=None, factory=FACTORY):
    """One effect: its intent, then (an hour later) its check, if any. Returns the effect id."""
    fields = {"effect_type": action, "effect_key": f"k{n}", "auto_policy": "b" * 64}
    if key_fields:
        fields["key_fields"] = key_fields
    eid = event(root, "intent", role="dev-lead", factory=factory, now=when, fields=fields)
    if result:
        later = records.now_iso(type("C", (), {"now": records.parse_time(when) + timedelta(hours=1)})())
        event(root, result, role="reviewer-1", factory=factory, now=later, fields={
            "effect_type": action, "effect_key": f"k{n}", "effect_id": eid, "checker": "reviewer-1",
            "evidence": {"note": "read back"},
            **({"next_check_at": "2026-12-31T07:00:00Z"} if result == "pending-check" else {})})
    return eid


def verified_row(root, n, first_day, start=0):
    return [effect(root, start + i, "verified", at(first_day + i // 2, 7 + (i % 2) * 6)) for i in range(n)]


def run(root, now=NOW):
    c = ctx(root, now=now)
    (root / "steward" / ".started").unlink(missing_ok=True)  # the 30-minute guard is tested elsewhere
    return steward.cli(["run"], c)


def proposals(root):
    out = []
    for p in sorted((root / "requests").glob("*.md")) if (root / "requests").is_dir() else []:
        fields, _ = records.read(p)
        if fields.get("topic") == TOPIC:
            out.append(fields)
    return out


# --------------------------------------------------------------------------
# The proposal
# --------------------------------------------------------------------------

def test_ten_verified_runs_in_30_days_write_one_proposal_and_change_nothing(setup):
    root = setup()
    effects = verified_row(root, 10, 20)
    rules_before = steward.rules(ctx(root), FACTORY)
    out = run(root)
    assert len(out["auto_proposals"]) == 1
    entry = out["auto_proposals"][0]
    assert (entry["factory"], entry["action"], entry["runs"]) == (FACTORY, ACTION, 10)
    assert entry["since"] == "2026-12-20T08:00:00Z"
    [req] = proposals(root)
    assert req["id"] == entry["request"] and req["kind"] == "ask-orchestrator" and req["role"] == "steward"
    assert req["question"].startswith(f"propose auto: {FACTORY} {ACTION}: 10 verified runs in a row")
    assert all(e in req["question"] for e in effects)  # the streak's effects are the evidence
    # Only a proposal: the rules in force still say approval, and no change file exists.
    assert steward.rules(ctx(root), FACTORY) == rules_before
    assert steward.rules(ctx(root), FACTORY)["actions"][ACTION] == "approval"
    assert not list(root.glob("**/changes/*.md"))
    # The report lists it and keys counts by factory and action.
    latest = json.loads((root / "steward" / "latest.json").read_text())
    assert latest["auto_proposals"] == out["auto_proposals"]
    assert latest["counts_per_action"] == {f"{FACTORY}:{ACTION}": 10}
    assert records.check_record(ctx(root), root / out["report"]) == []


def test_a_second_run_does_not_repeat_it(setup):
    root = setup()
    verified_row(root, 10, 20)
    run(root)
    effect(root, 99, "verified", at(29))  # the same streak grows
    assert run(root, now="2026-12-30T09:00:00Z")["auto_proposals"] == []
    assert len(proposals(root)) == 1


def test_nine_runs_are_not_enough_and_a_factory_may_set_its_own_count(setup):
    root = setup()
    verified_row(root, 9, 20)
    assert run(root)["auto_proposals"] == []
    root = setup(auto_after={"runs": 9, "days": 30})
    assert len(run(root, now="2026-12-30T09:00:00Z")["auto_proposals"]) == 1


def test_only_runs_inside_the_window_count(setup):
    root = setup()
    verified_row(root, 4, 1)  # 1 and 2 December: inside 30 days of NOW, outside 20
    verified_row(root, 6, 20, start=10)
    c = ctx(root)
    assert auto.counts(c, lambda f: 20) == {f"{FACTORY}:{ACTION}": 6}
    assert auto.counts(c, lambda f: 30) == {f"{FACTORY}:{ACTION}": 10}


@pytest.mark.parametrize("entry", [{"never_auto": True}, {"verifiable": False}, {"undo": None}])
def test_never_for_never_auto_unverifiable_or_without_undo(setup, entry):
    root = setup(**entry)
    verified_row(root, 10, 20)
    assert run(root)["auto_proposals"] == [] and proposals(root) == []


def test_never_for_an_action_already_auto(setup):
    root = setup(actions={ACTION: "auto"})
    verified_row(root, 10, 20)
    assert run(root)["auto_proposals"] == []


# --------------------------------------------------------------------------
# What ends or resets the streak
# --------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["failed", "unverifiable", "pending-check"])
def test_a_failed_unverifiable_or_pending_check_ends_the_streak(setup, bad):
    root = setup()
    verified_row(root, 5, 18)
    effect(root, 50, bad, at(21))
    verified_row(root, 9, 22, start=60)
    assert auto.counts(ctx(root)) == {f"{FACTORY}:{ACTION}": 9}
    assert run(root)["auto_proposals"] == []


def test_an_undo_ends_the_streak(setup):
    root = setup()
    first = verified_row(root, 5, 18)
    effect(root, 50, "verified", at(21), action="revert_merge", key_fields={"undoes": first[-1]})
    verified_row(root, 6, 22, start=60)
    assert auto.counts(ctx(root))[f"{FACTORY}:{ACTION}"] == 6
    assert run(root)["auto_proposals"] == []


def test_an_unchecked_effect_waits_at_the_end_but_ends_the_streak_in_the_middle(setup):
    root = setup()
    verified_row(root, 10, 18)
    effect(root, 50, None, at(28))  # still in flight: passed over
    assert auto.counts(ctx(root))[f"{FACTORY}:{ACTION}"] == 10
    effect(root, 51, "verified", at(29))  # a later run was checked: the unchecked one now breaks the row
    assert auto.counts(ctx(root))[f"{FACTORY}:{ACTION}"] == 1


def test_a_not_done_effect_never_happened_and_is_skipped(setup):
    root = setup()
    verified_row(root, 5, 18)
    eid = effect(root, 50, None, at(21))
    event(root, "not-done", factory=FACTORY, now=at(21, 9), fields={
        "effect_type": ACTION, "effect_key": "k50", "effect_id": eid, "evidence": {"note": "never merged"}})
    verified_row(root, 5, 22, start=60)
    assert auto.counts(ctx(root))[f"{FACTORY}:{ACTION}"] == 10


def demote(root, when, before, after):
    """An applied change on record, its diff written by the core's own writer (apply._diff_lines)."""
    from nslib import apply as apply_mod
    cid = "orchestrator-20261221T070000Z-dm01"
    diff = "\n".join(apply_mod._diff_lines({"actions": before}, {"actions": after}, f"factories.{FACTORY}"))
    path = root / "factories" / FACTORY / "changes" / f"{cid}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{records.dump_yaml({'id': cid, 'factory': FACTORY, 'diff': diff})}---\n")
    event(root, "change", factory=FACTORY, now=when, fields={"change": cid})
    return diff


@pytest.mark.parametrize("before,after,resets", [
    ({ACTION: "auto"}, {ACTION: "approval"}, True),
    ({ACTION: "auto", "env_var_change": "approval"}, {"env_var_change": "approval"}, True),  # dropped
    ({ACTION: "approval"}, {ACTION: "auto"}, False),
    ({"env_var_change": "auto"}, {"env_var_change": "approval"}, False),
])
def test_a_demotion_starts_the_streak_again(setup, before, after, resets):
    root = setup()
    verified_row(root, 6, 15)
    diff = demote(root, at(19), before, after)
    assert '"auto"' in diff  # the values as the core writes them, quoted
    verified_row(root, 6, 20, start=60)
    assert auto.counts(ctx(root))[f"{FACTORY}:{ACTION}"] == (6 if resets else 12)


def test_a_demotion_applied_by_the_core_resets_the_streak(tmp_path):
    """The whole path: init, a factory with the action auto, then the action moved back to approval
    by ``change propose`` and ``change apply``; the steward reads that real change."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apply"))
    from apply_helpers import SOURCE, approve, block, drive, make_type, nightshift_yaml, ok, validate, write

    from nslib import ledger

    top = tmp_path / "project-files"
    top.mkdir()
    (top / "principles.md").write_text("# Principles\n\n| Id | Rule |\n|---|---|\n| P1 | Keep it simple. |\n")
    root = top / "nightshift"
    body = write(tmp_path / "init.md", {"short": "Set up nightshift"}, block("nightshift.yaml", nightshift_yaml()))
    out = ok(root, "orchestrator", "init", "--from", body, now="2026-12-01T10:00:00Z")
    assert validate(root, out["change"])[0] == 0
    approve(root, out["change"], out["hash"])
    drive(root, out["change"])

    def change(text, command, when, loosen):
        req = write(tmp_path / f"{when[:10]}.md", {"command": command, "short": command[:40]},
                    block(f"factories/{FACTORY}/factory.yaml", text))
        extra = {"type_from": str(make_type(tmp_path / "master" / "types" / "devtype")), "type_source": SOURCE} \
            if command.startswith("/factory new") else {}
        if extra:
            req = write(tmp_path / f"{when[:10]}.md", {"command": command, "short": command[:40], **extra},
                        block(f"factories/{FACTORY}/factory.yaml", text))
        got = ok(root, "orchestrator", "change", "propose", "--factory", FACTORY, "--from", req, now=when)
        assert validate(root, got["id"])[0] == 0, validate(root, got["id"])[1]
        if loosen:
            approve(root, got["id"], got["hash"], factory=None if extra else FACTORY)
        drive(root, got["id"], factory=FACTORY)
        return got

    change(f"factory: {FACTORY}\nactions:\n  {ACTION}: auto\n", "/factory new devtype", "2026-12-02T10:00:00Z", True)
    verified_row(root, 6, 10)
    assert auto.counts(ctx(root))[f"{FACTORY}:{ACTION}"] == 6
    demotion = change(f"factory: {FACTORY}\nactions:\n  {ACTION}: approval\n", f"/factory {FACTORY} update",
                      "2026-12-19T10:00:00Z", False)
    assert demotion["class"] == "tighten" and f'actions.{ACTION}: "auto" -> "approval"' in demotion["diff"]
    assert any(e.get("change") == demotion["id"] for e in ledger.events(root, kind="change"))
    applied = [e for e in ledger.events(root, kind="change") if e.get("change") == demotion["id"]]
    assert len(applied) == 1  # applied by the core (the helper applies at its own clock, 30 Dec 10:00)
    assert auto.counts(ctx(root))[f"{FACTORY}:{ACTION}"] == 0  # the runs before it no longer count
    for n in range(4):
        effect(root, 70 + n, "verified", f"2026-12-30T{11 + n}:00:00Z")
    assert auto.counts(ctx(root, now="2026-12-31T07:00:00Z"))[f"{FACTORY}:{ACTION}"] == 4


@pytest.mark.parametrize("how", ["withdrawn", "rejected", "rejected: not yet"])
def test_a_declined_proposal_starts_the_streak_again(setup, how):
    root = setup()
    verified_row(root, 10, 10)
    [req] = run(root, now="2026-12-16T07:00:00Z")["auto_proposals"]
    if how == "withdrawn":
        event(root, "withdrawn", factory=FACTORY, now=at(16, 9), fields={"request": req["request"], "reason": "x"})
    else:
        event(root, "answer", factory=FACTORY, now=at(16, 9), fields={"request": req["request"], "answer": how})
    verified_row(root, 9, 17, start=60)
    assert auto.counts(ctx(root))[f"{FACTORY}:{ACTION}"] == 9
    assert run(root)["auto_proposals"] == []
    effect(root, 99, "verified", at(29, 1))
    assert len(run(root, now="2026-12-30T09:00:00Z")["auto_proposals"]) == 1  # a new streak, a new proposal
    assert len(proposals(root)) == 2


def test_an_answer_other_than_the_decline_does_not_reset(setup):
    root = setup()
    verified_row(root, 10, 10)
    [req] = run(root, now="2026-12-16T07:00:00Z")["auto_proposals"]
    event(root, "answer", factory=FACTORY, now=at(16, 9), fields={"request": req["request"], "answer": "not now"})
    verified_row(root, 2, 17, start=60)
    assert auto.counts(ctx(root))[f"{FACTORY}:{ACTION}"] == 12
    assert run(root)["auto_proposals"] == []  # the same streak was proposed already


def test_an_open_proposal_from_an_earlier_streak_is_not_doubled(setup):
    root = setup()
    verified_row(root, 10, 5)
    run(root, now="2026-12-11T07:00:00Z")
    effect(root, 50, "failed", at(12))
    verified_row(root, 10, 13, start=60)
    assert run(root)["auto_proposals"] == [] and len(proposals(root)) == 1


# --------------------------------------------------------------------------
# steward run: audit build is part of the run
# --------------------------------------------------------------------------

def test_run_builds_the_audit(setup):
    root = setup()
    out = run(root)
    assert out["audit"]["path"] == "AUDIT.md" and (root / "AUDIT.md").is_file()
    assert out["proposals"] == [] and out["auto_proposals"] == []


# --------------------------------------------------------------------------
# The other resets, on events written by the core's own effect and ledger commands
# --------------------------------------------------------------------------

def test_failed_undone_and_declined_runs_reset_on_real_effect_events(ns_root):
    """Intents, dones and checks through ``effect`` (effects.cli), a decline through ``ledger.append``."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "effects"))
    from effects_support import HASH_A, Ctx, Project

    from nslib import effects, ledger
    p = Project(ns_root)
    clock = iter(records.parse_time("2026-12-20T00:00:00Z") + timedelta(minutes=10 * i) for i in range(1000))

    def run(role, *argv):
        return effects.cli(list(argv), Ctx(p.root, role, next(clock)))

    def post(n, result="verified", undoes=None):
        key = f"post=p{n}" + (f",undoes={undoes}" if undoes else "")
        i = run("dev-lead", "intent", "publish_post", "--factory", "dev", "--key", key, "--content-hash", HASH_A,
                "--auto", p.policy_hash)["intent"]
        run("dev-lead", "done", i, "--set", f"url=https://social.example.com/p/{n}")
        args = ["check", i, "--result", result, "--set", "note=read back"]
        if result == "pending-check":
            args += ["--next-check-at", "2026-12-31T07:00:00Z"]
        run("reviewer", *args)
        return i

    def count():
        return auto.counts(Ctx(p.root, "steward", records.parse_time("2026-12-30T07:00:00Z")))["dev:publish_post"]

    first = [post(n) for n in range(3)]
    assert count() == 3
    post(10, "failed")
    assert count() == 0
    [post(n) for n in range(20, 23)]
    post(30, "pending-check")
    assert count() == 0
    [post(n) for n in range(40, 44)]
    assert count() == 4
    post(50, undoes=first[0])  # undoing an effect from an earlier, already ended row changes nothing now
    assert count() == 5
    post(51, undoes=post(52))  # a real intent whose key carries undoes=<p52>: p52 ends the row
    assert count() == 1  # only the undo itself, verified, counts
    # A declined proposal: the steward's request, then the orchestrator's answer with the decline.
    req = records.write_record(Ctx(p.root, "steward", next(clock)), "request", {
        "short": "Propose auto: publish_post", "kind": "ask-orchestrator", "factory": "dev",
        "topic": "propose auto: dev publish_post", "question": "propose auto: dev publish_post", "why": "test",
        "urgency": "whenever", "deadline": None, "safe_default": "none", "blocks": []})["id"]
    post(60)
    ledger.append(Ctx(p.root, "orchestrator", next(clock)), "answer", factory="dev",
                  source={"kind": "card", "id": "decision-2"}, hash=HASH_A,
                  fields={"request": req, "answer": "rejected: not yet", "policy_hash": p.policy_hash})
    assert count() == 0
    post(61)
    assert count() == 1
