"""S2 T3: status/releases.json and P-numbers (plan status-generators v1, acceptance checks 5 and 6)."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from releases_support import CAPABILITIES, CORE, NOW, Ctx, Project, ledger
from nslib import NotFound, Refused, UsageError, numbers, releases


@pytest.fixture
def p(ns_root, tmp_path, monkeypatch):
    return Project(ns_root, tmp_path, monkeypatch)


def run(p, now=NOW, role="orchestrator"):
    return releases.write(Ctx(p.root, role, now))


def by_effect(out):
    return {r["effect"]: r for r in out["releases"]}


def validator():
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(f.read_text()) for f in (CORE / "schemas" / "records").glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((CORE / "schemas" / "records" / "releases.json").read_text())
    return jsonschema.Draft202012Validator(s, registry=registry)


# ---------------------------------------------------------------- check 5: which effects are releases


def test_writes_a_file_that_validates_with_each_field(p):
    merge = p.effect(2)
    out = run(p)
    data = json.loads((p.root / "status" / "releases.json").read_text())
    validator().validate(data)
    assert out["written"] == "status/releases.json" and out["numbered"] == ["P-1"]
    (r,) = data["releases"]
    assert r == {
        "number": "P-1", "effect": merge,
        "title": "Merge a reviewed pull request into the base branch set for its repo, with a merge commit: "
                 "repo app, pr 42, head_commit 9f8e7d6",
        "short": "merge_code_pr pr 42", "kind": "deploy", "factory": "acme",
        "done_at": (NOW - timedelta(hours=2) + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "approval": "orchestrator-20261230T080000Z-ap01",
        "check": {"state": "waiting", "next_check_at": None, "event": None},
        "undo": "Open and merge a revert pull request (itself a merge_code_pr).",
        "limits": None, "incident": None}
    assert len(r["short"]) <= 28


def test_a_merge_with_no_deploy_is_no_release(p):
    p.effect(2, evidence={"url": "https://example.invalid/pr/42", "merge_sha": "abc"})
    p.effect(2, key={"repo": "app", "pr": 43, "head_commit": "1234567"}, evidence={"deploy": ""})
    out = run(p)
    assert out["releases"] == [] and out["numbered"] == []


def test_a_release_older_than_48_hours_has_no_entry(p):
    old = p.effect(48 + 1 / 60 + 0.01)
    edge = p.effect(48 - 0.5, key={"repo": "app", "pr": 43, "head_commit": "1234567"})
    assert set(by_effect(run(p))) == {edge}
    assert old not in json.dumps(json.loads((p.root / "status" / "releases.json").read_text()))


def test_effects_never_done_not_done_or_never_releases_have_no_entry(p):
    p.effect(1, result=None)  # intent only
    p.effect(1, key={"repo": "app", "pr": 44, "head_commit": "1234567"}, result="not-done",
             evidence={"note": "never happened"})
    p.effect(1, effect_type="env_var_change", key={"variable": "FLAGS", "target": "prod", "request": "r1"},
             evidence={"deploy": "dpl-9"})  # release_kind none
    assert run(p)["releases"] == []


def test_done_by_owner_and_auto_and_newest_first(p):
    by_owner = p.effect(5, result="done-by-owner")
    auto = p.effect(1, effect_type="rollback_site", key={"target": "prod", "deploy": "dpl-0", "incident": "inc-7"},
                    evidence={"rollback": "dpl-0"}, auto=True)
    out = run(p)
    assert [r["effect"] for r in out["releases"]] == [auto, by_owner]
    r = by_effect(out)[auto]
    assert "approval" not in r and r["auto_policy"]
    assert r["kind"] == "rollback" and r["incident"] == "inc-7"
    assert r["limits"] == CAPABILITIES  # through a host: the host adapter's declared capabilities
    assert by_effect(out)[by_owner]["limits"] is None  # not through a host
    validator().validate(json.loads((p.root / "status" / "releases.json").read_text()))


def test_limits_are_none_when_no_host_adapter_declares_any(p, monkeypatch):
    from nslib import adapters
    monkeypatch.setattr(adapters, "search_dirs", lambda role: [])
    auto = p.effect(1, effect_type="rollback_site", key={"target": "prod", "deploy": "dpl-0", "incident": "inc-7"},
                    evidence={"rollback": "dpl-0"}, auto=True)
    assert by_effect(run(p))[auto]["limits"] is None


@pytest.mark.parametrize("checks,expected", [
    ([], {"state": "waiting", "next_check_at": None}),
    ([("pending-check", {"next_check_at": "2026-12-30T17:00:00Z"})],
     {"state": "waiting", "next_check_at": "2026-12-30T17:00:00Z"}),
    ([("pending-check", {"next_check_at": "2026-12-30T17:00:00Z"}), ("verified", {})],
     {"state": "verified", "next_check_at": None}),
    ([("failed", {})], {"state": "failed", "next_check_at": None}),
    ([("unverifiable", {})], {"state": "unverifiable", "next_check_at": None}),
])
def test_check_state_follows_the_latest_check_event(p, checks, expected):
    merge = p.effect(3)
    last = None
    for i, (kind, extra) in enumerate(checks):
        last = p.check(merge, kind, 2 - i * 0.5, **extra)
    check = by_effect(run(p))[merge]["check"]
    assert check == {**expected, "event": last}


def test_only_the_orchestrator_runs_it(p):
    p.effect(1)
    for role in ("acme-lead", "steward"):
        with pytest.raises(Refused):
            run(p, role=role)
    assert not (p.root / "status" / "releases.json").exists()
    assert ledger.events(p.root, kind="numbered") == []
    with pytest.raises(UsageError):
        releases.cli(["--all"], Ctx(p.root, "orchestrator"))


def test_rewritten_only_when_content_changes(p):
    p.effect(1)
    assert "written" in run(p)
    again = run(p, now=NOW + timedelta(minutes=5))
    assert again["unchanged"] == "status/releases.json" and "written" not in again
    assert json.loads((p.root / "status" / "releases.json").read_text())["written_at"] == "2026-12-30T16:00:00Z"


# ---------------------------------------------------------------- check 6: P-numbers


def test_a_release_keeps_its_number_across_rebuilds_and_numbers_are_never_reused(p):
    first = p.effect(47)
    second = p.effect(3, key={"repo": "app", "pr": 43, "head_commit": "1234567"})
    out = run(p)
    assert {r["effect"]: r["number"] for r in out["releases"]} == {first: "P-1", second: "P-2"}
    # the status file is lost: the rebuild finds the same numbers in the ledger
    (p.root / "status" / "releases.json").unlink()
    again = run(p)
    assert again["numbered"] == [] and {r["effect"]: r["number"] for r in again["releases"]} == {first: "P-1", second: "P-2"}
    # two hours later the first has left the window; a new release takes P-3, never P-1
    later = NOW + timedelta(hours=2)
    third = p.effect(-1.5, key={"repo": "app", "pr": 44, "head_commit": "7654321"})
    out = run(p, now=later)
    assert {r["effect"]: r["number"] for r in out["releases"]} == {second: "P-2", third: "P-3"}
    assert out["numbered"] == ["P-3"]
    assert len(ledger.events(p.root, kind="numbered")) == 3


def test_number_give_p_writes_a_numbered_event_citing_the_done_event(p):
    merge = p.effect(1)
    number, eid = numbers.give(Ctx(p.root, "orchestrator"), "P", merge, None)
    assert number == "P-1"
    (ev,) = ledger.events(p.root, kind="numbered")
    done = ledger.events(p.root, kind="done")[0]
    assert ev["id"] == eid and ev["number"] == "P-1" and ev["effect_id"] == merge
    assert ev["source"] == {"kind": "ledger", "id": done["id"]} and ev["hash"] == done["hash"]
    assert ev["factory"] == "acme" and ev["role"] == "orchestrator"
    found, nxt, problems = numbers.scan(p.root)
    assert found["P-1"]["for"] == merge and nxt["P"] == 2 and problems == []
    assert run(p)["releases"][0]["number"] == "P-1"  # releases uses the number already given


def test_number_give_p_refusals(p):
    merge = p.effect(1)
    open_intent = p.effect(1, key={"repo": "app", "pr": 43, "head_commit": "1234567"}, result=None)
    ctx = Ctx(p.root, "orchestrator")
    with pytest.raises(Refused):
        numbers.give(Ctx(p.root, "acme-lead"), "P", merge, None)
    with pytest.raises(NotFound):
        numbers.give(ctx, "P", "orchestrator-20261230T090000Z-none", None)
    with pytest.raises(Refused):
        numbers.give(ctx, "P", open_intent, None)  # not done
    numbers.give(ctx, "P", merge, None)
    with pytest.raises(Refused) as exc:
        numbers.give(ctx, "P", merge, None)
    assert "P-1" in str(exc.value)
    with pytest.raises(UsageError):
        numbers.give(ctx, "P", "not-an-id", None)


def test_number_give_through_ns(p, capsys):
    import ns
    merge = p.effect(1)
    base = ["--root", str(p.root), "--now", "2026-12-30T16:00:00Z", "--role", "orchestrator", "number", "give"]
    assert ns.main(base + ["P", "--for", merge]) == 0
    assert json.loads(capsys.readouterr().out)["number"] == "P-1"
    assert ns.main(base + ["P", "--for", merge]) == 3
    capsys.readouterr()
    assert ns.main(base + ["P", "--for", "orchestrator-20261230T090000Z-none"]) == 4
    capsys.readouterr()
    assert ns.main(base + ["R", "--for", merge]) == 2  # an R-number still needs --hash
    capsys.readouterr()
    assert ns.main(["--root", str(p.root), "number", "find", "P-1"]) == 0
    assert json.loads(capsys.readouterr().out)["for"] == merge


def test_a_removed_factory_does_not_stop_the_others(p):
    gone = p.effect(1, factory="old-site")
    kept = p.effect(1, key={"repo": "app", "pr": 43, "head_commit": "1234567"})
    assert set(by_effect(run(p))) == {kept} and gone
