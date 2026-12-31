"""core-follow-ups-5 T2: a card approval cites the owner's tap (acceptance check 2).

Each tap on a decision card is a message of its own, with the card's id (``decision_id``), the
card's question and the tapped option. The steward reads it by its id and hands in what it read as
``taps``; the run confirms the approval from it, or flags it. Ids here are made up.
"""
import json
import sys
from pathlib import Path

import pytest

from steward_support import NOW, code_host, ctx, event

from nslib import Refused, UsageError, ledger, records, steward

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "effects"))
import effects_support as E  # noqa: E402
from effects_support import fake_adapter  # noqa: E402,F401 (fixture)

CORE = Path(__file__).resolve().parents[2]
SKILL = CORE / "skill" / "nightshift-core"
SINCE = "2026-12-29T00:00:00Z"
RID = "dev-lead-20261230T050000Z-rq01"
OTHER = "dev-lead-20261230T050000Z-rq02"
TAP, CARD = "cmsg_01ExampleTap", "cmsg_01ExampleCard"
QUESTION = "R-8 · cccc · Approve setting FLAGS_URL?"


def asked(root, rid=RID, number="R-8", **extra):
    return event(root, "asked", source=f"file:requests/{rid}.md", now="2026-12-30T05:01:00Z",
                 fields={"number": number, "request": rid, **extra})


def approval(root, source=f"tap:{TAP}", rid=RID, option="Approve", **over):
    fields = {"for": "effect", "request": rid, "approved_by": "owner", **over}
    if option:
        fields["option"] = option
    return event(root, "approval", source=source, fields=fields, now="2026-12-30T06:00:00Z")


def reading(**over):
    return {"tap": TAP, "result": "read", "by_owner": True, "decision_id": CARD, "question": QUESTION,
            "option": "Approve", "approves": True, **over}


def run(root, tmp_path, *taps, now=NOW, since=SINCE, **lists):
    p = tmp_path / "findings.md"
    p.write_text(records.join_front_matter({"checks": [], "flags": [], "taps": list(taps), **lists}))
    return steward.run(ctx(root, now=now), since=since, own=steward.load_own(str(p), root))


def latest(root):
    return json.loads((root / "steward" / "latest.json").read_text())


def tap_flags(out):
    return [f for f in out["flags"] if f["check"] == "approvals"]


@pytest.fixture
def root(project):
    code_host(project, [])
    asked(project)
    return project


# ------------------------------------------------------------------ confirmed at its source


def test_the_owners_matching_tap_confirms_on_the_first_run(root, tmp_path):
    eid = approval(root)
    out = run(root, tmp_path, reading())
    assert out["to_confirm"] == [] and out["followed"] == [] and tap_flags(out) == []
    assert latest(root)["confirmed"] == [eid] and latest(root)["confirmed_on_record"] == []
    assert records.check_record(ctx(root), root / out["report"]) == []
    # and it never becomes a second-run flag
    second = run(root, tmp_path, now="2026-12-31T07:00:00Z", since="2026-12-30T07:00:00Z")
    assert tap_flags(second) == [] and second["to_confirm"] == []


def test_a_card_id_on_the_asked_event_is_enough(project, tmp_path):
    code_host(project, [])
    asked(project, card=CARD)
    eid = approval(project)
    run(project, tmp_path, reading(question="Approve setting FLAGS_URL?"))
    assert latest(project)["confirmed"] == [eid]


def test_one_left_unread_yesterday_is_confirmed_today(root, tmp_path):
    eid = approval(root)
    first = run(root, tmp_path)
    assert [(t["event"], t["option"]) for t in first["to_confirm"]] == [(eid, "Approve")]
    second = run(root, tmp_path, reading(), now="2026-12-31T07:00:00Z", since="2026-12-30T07:00:00Z")
    assert second["to_confirm"] == [] and tap_flags(second) == [] and latest(root)["confirmed"] == [eid]


# ------------------------------------------------------------------ flags


@pytest.mark.parametrize("over,says", [
    ({"by_owner": False}, "isn't the owner's"),
    ({"option": "Not now", "approves": False}, "isn't the recorded one"),
    ({"option": "approve"}, "isn't the recorded one"),
    ({"question": "R-88 · cccc · Approve something else?"}, "doesn't name request"),
    ({"question": "AR-8 · Approve something else?"}, "doesn't name request"),
])
def test_a_tap_that_doesnt_match_is_a_flag_followed_through_its_request(root, tmp_path, over, says):
    eid = approval(root)
    out = run(root, tmp_path, reading(**over))
    [fl] = tap_flags(out)
    assert says in fl["what"] and eid in fl["what"] and TAP in fl["evidence"]
    assert latest(root)["confirmed"] == [] and out["to_confirm"] == []
    assert out["followed"] == [{"event": eid, "request": fl["request"]}]
    assert next(c for c in latest(root)["checks"] if c["check"] == "approvals")["result"] == "flag"


def test_a_recorded_option_that_doesnt_approve_is_a_flag(root, tmp_path):
    approval(root, option="Not now")
    [fl] = tap_flags(run(root, tmp_path, reading(option="Not now", approves=False)))
    assert "doesn't approve" in fl["what"] and latest(root)["confirmed"] == []


def test_an_approval_with_no_recorded_option_is_a_flag(root, tmp_path):
    approval(root, option=None)
    [fl] = tap_flags(run(root, tmp_path, reading()))
    assert "isn't the recorded one" in fl["what"]


def test_a_tap_on_another_card_is_a_flag(project, tmp_path):
    code_host(project, [])
    asked(project, card="cmsg_01OtherCard")
    approval(project)
    [fl] = tap_flags(run(project, tmp_path, reading()))  # the question names R-8, the card id decides
    assert "another card" in fl["what"] and CARD in fl["evidence"]


def test_a_request_with_no_number_cant_be_matched(project, tmp_path):
    code_host(project, [])
    approval(project)
    [fl] = tap_flags(run(project, tmp_path, reading()))
    assert "no number given" in fl["what"] and latest(project)["confirmed"] == []


def test_a_missing_tap_is_a_flag(root, tmp_path):
    eid = approval(root)
    out = run(root, tmp_path, {"tap": TAP, "result": "missing"})
    [fl] = tap_flags(out)
    assert "doesn't exist" in fl["what"] and latest(root)["confirmed"] == []
    assert [f["event"] for f in out["followed"]] == [eid] and out["to_confirm"] == []


def test_an_unreadable_tap_is_a_flag_and_stays_to_confirm(root, tmp_path):
    eid = approval(root)
    out = run(root, tmp_path, {"tap": TAP, "result": "unreadable"})
    [fl] = tap_flags(out)
    assert "couldn't be read" in fl["what"] and fl["request"]
    assert [t["event"] for t in out["to_confirm"]] == [eid]
    assert latest(root)["confirmed"] == [] and out["followed"] == []
    # still unread the next day: it joins the same request
    second = run(root, tmp_path, now="2026-12-31T07:00:00Z", since="2026-12-30T07:00:00Z")
    assert {f["request"] for f in tap_flags(second)} == {fl["request"]}


def test_each_approval_of_one_tap_is_judged_on_its_own_request(root, tmp_path):
    asked(root, OTHER, "R-9")
    good, bad = approval(root), approval(root, rid=OTHER)
    out = run(root, tmp_path, reading())
    assert latest(root)["confirmed"] == [good]
    [fl] = tap_flags(out)
    assert bad in fl["what"] and [f["event"] for f in out["followed"]] == [bad]


def test_a_followed_approval_isnt_confirmed_by_a_later_reading(root, tmp_path):
    eid = approval(root)
    run(root, tmp_path, reading(by_owner=False))
    out = run(root, tmp_path, reading(), now="2026-12-31T07:00:00Z")  # the same window again
    assert latest(root)["confirmed"] == [] and [f["event"] for f in out["followed"]] == [eid]


def test_the_stewards_own_flag_wins_over_a_matching_tap(root, tmp_path):
    eid = approval(root)
    out = run(root, tmp_path, reading(), flags=[{"check": "approvals", "what": "the card isn't ours",
                                                "events": [eid]}])
    assert latest(root)["confirmed"] == [] and [f["event"] for f in out["followed"]] == [eid]


def test_steward_check_lists_a_tap_to_read(root):
    eid = approval(root)
    out = steward.cli(["check", "--only", "approvals", "--since", SINCE], ctx(root))
    assert [(t["event"], t["source"]["id"], t["option"]) if isinstance(t["source"], dict)
            else (t["event"], t["source"].split(":", 1)[1], t["option"]) for t in out["to_confirm"]] == [
                (eid, TAP, "Approve")]


# ------------------------------------------------------------------ the findings file


@pytest.mark.parametrize("bad", [
    {"result": "read"}, {"tap": TAP}, {"tap": TAP, "result": "ok"}, {"tap": TAP, "result": "read"},
    reading(by_owner="yes"), reading(approves=None), reading(decision_id=""), "text",
])
def test_a_reading_that_misses_a_field_is_refused(root, tmp_path, bad):
    approval(root)
    with pytest.raises(UsageError):
        run(root, tmp_path, bad)
    assert not (root / "steward" / "latest.json").exists()


def test_a_tap_no_approval_cites_and_one_given_twice_are_refused(root, tmp_path):
    approval(root)
    with pytest.raises(UsageError, match="no approval cites"):
        run(root, tmp_path, reading(tap="cmsg_01Nobody"))
    with pytest.raises(UsageError, match="its own tap"):
        run(root, tmp_path, reading(), reading())


@pytest.mark.parametrize("key,says", [("confirmed", "under taps"), ("confirmed_on_record", "holds only")])
def test_a_tap_approval_is_never_confirmed_by_hand(root, tmp_path, key, says):
    eid = approval(root)
    with pytest.raises(UsageError, match=says):
        run(root, tmp_path, **{key: [eid]})


# ------------------------------------------------------------------ older approvals


def test_a_card_source_keeps_its_path_even_when_it_holds_a_taps_id(root, tmp_path):
    eid = approval(root, source=f"card:{TAP}")
    with pytest.raises(UsageError, match="no approval cites"):
        run(root, tmp_path, reading())
    out = run(root, tmp_path, now="2026-12-30T08:00:00Z", confirmed_on_record=[eid])
    assert out["to_confirm"] == [] and latest(root)["confirmed_on_record"] == [eid]
    assert latest(root)["confirmed"] == []


# ------------------------------------------------------------------ the ledger


def append(root, kind, source, *sets):
    p = root / "requests" / f"{RID}.md"
    p.parent.mkdir(exist_ok=True)
    p.write_text(records.join_front_matter({"id": RID, "kind": "approval", "factory": "dev"}))
    argv = ["append", kind, "--factory", "dev", "--source", source, "--hash", "c" * 64, "--set", f"request={RID}"]
    for s in sets:
        argv += ["--set", s]
    return ledger.cli(argv, ctx(root, role="orchestrator"))


def test_ledger_append_takes_a_tap_with_its_option(root):
    sets = ("for=effect", "approved_by=owner")
    with pytest.raises(UsageError, match="tap source needs --set option"):
        append(root, "approval", f"tap:{TAP}", *sets)
    out = append(root, "approval", f"tap:{TAP}", *sets, "option=Approve")
    fields, _ = records.read(root / out["path"])
    assert fields["source"] == {"kind": "tap", "id": TAP} and fields["option"] == "Approve"
    assert records.check_record(ctx(root), root / out["path"]) == []


def test_only_an_approval_cites_a_tap(root):
    with pytest.raises(Refused, match="an answer cites a card, message"):
        append(root, "answer", f"tap:{TAP}", "answer=Tuesday", "option=Tuesday")


# ------------------------------------------------------------------ effect intent


TAP_SOURCE = {"kind": "tap", "id": TAP}


def intent(p, approval_id):
    return p.run("dev-lead", "intent", "merge_code_pr", "--factory", "dev", "--key",
                 "pr=42,head_commit=9f8e7d6,repo=app", "--content-hash", E.HASH_A, "--approval", approval_id)


def test_effect_intent_takes_a_tap_sourced_approval(ns_root, fake_adapter):  # noqa: F811
    p = E.Project(ns_root)
    a = p.approval(source=TAP_SOURCE, option="Approve")
    intent(p, a)
    [ev] = ledger.events(ns_root, kind="intent")
    assert ev["approval"] == a and ev["approval_source"] == TAP_SOURCE


@pytest.mark.parametrize("over,reason", [
    ({"role": "dev-lead"}, "not written by the orchestrator"),
    ({"approved_by": "AR-1"}, "only the owner"),
    ({"approved_by": "dev-lead"}, "only the owner"),
    ({"hash": E.HASH_B}, "content hash"),
])
def test_effect_intent_still_refuses_a_bad_tap_sourced_approval(ns_root, fake_adapter, over, reason):  # noqa: F811
    p = E.Project(ns_root)
    a = p.approval(source=TAP_SOURCE, option="Approve", **over)
    with pytest.raises(Refused, match=reason):
        intent(p, a)
    assert ledger.events(ns_root, kind="intent") == []


# ------------------------------------------------------------------ docs


def test_the_roles_say_how_a_tap_is_recorded_and_read():
    orch = (SKILL / "roles" / "orchestrator.md").read_text()
    replies = (SKILL / "replies.md").read_text()
    stew = (SKILL / "roles" / "steward.md").read_text()
    formats = (CORE / "docs" / "formats.md").read_text()
    assert "every new card approval its tap as the source, `--source tap:<message id>`" in orch
    assert "Every new approval given on a card cites the owner's tap, `tap:<message id>`" in replies
    assert stew.count("**A tap source**") == 1 and "never counts as confirmed" in stew
    assert formats.count("- **Source kind `tap`.**") == 1
