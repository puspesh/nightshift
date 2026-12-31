"""core-follow-ups-4 T1: the tapped card option (acceptance check 1, and check 3 for `option`).

`ledger append approval|answer` with a card source needs `option` and refuses it for other sources;
the steward lists a card-sourced approval it passes on its recorded option under `confirmed_on_record`,
apart from `confirmed`; events without `option` are handled as before.
"""
import json
import sys
from pathlib import Path

import pytest

from ns_helpers import request_body
from nslib import UsageError, records

CORE = Path(__file__).resolve().parents[2]
SKILL = CORE / "skill" / "nightshift-core"
RID = "dev-lead-20261230T100211Z-a7k2"


def make_request(root, rid=RID):
    p = root / "requests" / f"{rid}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(records.join_front_matter(request_body(id=rid)))
    return rid


def approval(run, source, *extra):
    return run("--role", "orchestrator", "ledger", "append", "approval", "--factory", "development",
               "--source", source, "--hash", "c" * 64, "--set", f"request={RID}", "--set", "for=effect",
               "--set", "approved_by=owner", *extra)


def answer(run, source, *extra):
    return run("--role", "orchestrator", "ledger", "append", "answer", "--source", source,
               "--set", f"request={RID}", "--set", "answer=Tuesday", *extra)


# ------------------------------------------------------------------ the event


@pytest.mark.parametrize("write", [approval, answer])
def test_a_card_source_needs_the_option(run, ns_root, write):
    make_request(ns_root)
    code, out = write(run, "card:dec_example1")
    assert code == 2 and "option" in out["error"]["message"], out
    code, out = write(run, "card:dec_example1", "--set", "option=   ")
    assert code == 2, out
    assert not list((ns_root / "ledger").rglob("*.md")) if (ns_root / "ledger").exists() else True


@pytest.mark.parametrize("write", [approval, answer])
def test_the_option_is_recorded_word_for_word(run, ns_root, write):
    make_request(ns_root)
    code, out = write(run, "card:dec_example1", "--set", "option=Approve, and ship it today")
    assert code == 0, out
    fields, _ = records.read(ns_root / out["path"])
    assert fields["option"] == "Approve, and ship it today"


@pytest.mark.parametrize("write,source", [(approval, "message:cmsg_01Owner"), (answer, "message:cmsg_01Owner"),
                                          (approval, "pr:7@" + "9" * 40)])
def test_other_sources_take_no_option(run, ns_root, write, source):
    make_request(ns_root)
    code, out = write(run, source, "--set", "option=Approve")
    assert code == 2 and "only for a card source" in out["error"]["message"], out
    code, out = write(run, source)
    assert code != 2, out  # without it, as before (a pr source is checked elsewhere)


def test_an_event_without_option_still_reads(ns_root):
    """Events written before T1 have no option: the ledger reads them as before."""
    from nslib import ledger
    d = ns_root / "ledger" / "2026-12"
    d.mkdir(parents=True)
    (d / "orchestrator-20261229T100000Z-ap01.md").write_text(records.join_front_matter({
        "id": "orchestrator-20261229T100000Z-ap01", "kind": "approval", "written_at": "2026-12-29T10:00:00Z",
        "role": "orchestrator", "source": "card:dec_old", "request": RID, "for": "effect",
        "approved_by": "owner", "hash": "c" * 64}))
    [e] = ledger.events(ns_root, kind="approval")
    assert "option" not in e


def test_the_schema_has_option_on_approval_and_answer():
    s = json.loads((CORE / "schemas" / "records" / "ledger-event.json").read_text())
    assert s["properties"]["option"]["type"] == "string" and s["properties"]["option"]["minLength"] == 1
    assert "option" not in s.get("required", [])


# ------------------------------------------------------------------ the steward


@pytest.fixture
def steward_project(tmp_path, monkeypatch):
    sys.path.insert(0, str(CORE / "tests" / "steward"))
    import steward_support as S
    root = tmp_path / "nightshift"
    root.mkdir()
    S.make_project(root, monkeypatch)
    S.code_host(root, [])
    return root, S


def card_approval(root, S, rid, option=None, source="card:dec_1"):
    req = root / "requests" / f"{rid}.md"
    req.parent.mkdir(parents=True, exist_ok=True)
    req.write_text(records.join_front_matter(request_body(id=rid)))
    fields = {"request": rid, "for": "effect", "approved_by": "owner"}
    if option:
        fields["option"] = option
    return S.event(root, "approval", source=source, fields=fields)


def findings(tmp_path, **lists):
    p = tmp_path / "findings.md"
    p.write_text(records.join_front_matter({"checks": [], "flags": [], **lists}))
    return str(p)


def test_to_confirm_carries_the_recorded_option(steward_project):
    root, S = steward_project
    from nslib import steward
    with_opt = card_approval(root, S, "dev-lead-20261230T060000Z-rq01", option="Approve")
    without = card_approval(root, S, "dev-lead-20261230T060100Z-rq02")
    _, _, extra = steward.run_checks(S.ctx(root), ["approvals"], since="2026-12-29T00:00:00Z")
    entries = {t["event"]: t for t in extra["to_confirm"]}
    assert entries[with_opt]["option"] == "Approve"
    assert "option" not in entries[without]  # handled as today


def test_confirmed_on_record_is_kept_apart_everywhere(steward_project, tmp_path):
    root, S = steward_project
    from nslib import steward
    on_record = card_approval(root, S, "dev-lead-20261230T060000Z-rq01", option="Approve")
    read = card_approval(root, S, "dev-lead-20261230T060100Z-rq02", source="message:cmsg_01Owner")
    own = steward.load_own(findings(tmp_path, confirmed=[read], confirmed_on_record=[on_record]), root)
    out = steward.run(S.ctx(root), since="2026-12-29T00:00:00Z", own=own)
    assert out["to_confirm"] == []  # both are settled, neither is carried
    latest = json.loads((root / "steward" / "latest.json").read_text())
    assert latest["confirmed"] == [read] and latest["confirmed_on_record"] == [on_record]
    fields, body = records.read(root / out["report"])
    assert fields["confirmed_on_record"] == [on_record] and fields["confirmed"] == [read]
    assert "## Approval sources confirmed on record" in body
    on_part = body.split("## Approval sources confirmed on record", 1)[1]
    assert on_record in on_part and read not in on_part
    assert "the tap itself is the orchestrator's word" in on_part
    assert records.check_record(S.ctx(root), root / out["report"]) == []


def test_one_left_out_of_both_lists_is_carried_and_flagged(steward_project, tmp_path):
    root, S = steward_project
    from nslib import steward
    eid = card_approval(root, S, "dev-lead-20261230T060000Z-rq01", option="Approve")
    first = steward.run(S.ctx(root), since="2026-12-29T00:00:00Z", own=steward.load_own(findings(tmp_path), root))
    assert [t["event"] for t in first["to_confirm"]] == [eid]
    later = S.ctx(root, now="2026-12-31T07:00:00Z")
    second = steward.run(later, since="2026-12-30T08:00:00Z", own=steward.load_own(findings(tmp_path), root))
    assert any(f["what"] == f"approval {eid} still unconfirmed after a second run" for f in second["flags"])


def test_a_card_option_approval_under_confirmed_is_refused(steward_project, tmp_path):
    root, S = steward_project
    from nslib import steward
    eid = card_approval(root, S, "dev-lead-20261230T060000Z-rq01", option="Approve")
    with pytest.raises(UsageError, match="confirmed_on_record"):
        steward.run(S.ctx(root), since="2026-12-29T00:00:00Z",
                    own=steward.load_own(findings(tmp_path, confirmed=[eid]), root))
    assert not (root / "steward" / "latest.json").exists()


@pytest.mark.parametrize("case", ["message", "card without option", "no such event", "not an approval"])
def test_confirmed_on_record_takes_only_card_option_events(steward_project, tmp_path, case):
    root, S = steward_project
    from nslib import steward
    if case == "message":
        eid = card_approval(root, S, "dev-lead-20261230T060000Z-rq01", source="message:cmsg_01Owner")
    elif case == "card without option":
        eid = card_approval(root, S, "dev-lead-20261230T060000Z-rq01")
    elif case == "no such event":
        eid = "orchestrator-20261230T060000Z-zz99"
    else:
        eid = S.event(root, "change", factory=None, fields={"change": "orchestrator-20261229T070000Z-init"})
    with pytest.raises(UsageError, match="confirmed_on_record holds only"):
        steward.run(S.ctx(root), since="2026-12-29T00:00:00Z",
                    own=steward.load_own(findings(tmp_path, confirmed_on_record=[eid]), root))


def test_a_card_approval_without_option_may_still_be_confirmed(steward_project, tmp_path):
    root, S = steward_project
    from nslib import steward
    eid = card_approval(root, S, "dev-lead-20261230T060000Z-rq01")  # written before T1: read as today
    out = steward.run(S.ctx(root), since="2026-12-29T00:00:00Z",
                      own=steward.load_own(findings(tmp_path, confirmed=[eid]), root))
    assert out["to_confirm"] == []


@pytest.mark.parametrize("bad", ["not-an-id!", 5, {"x": 1}])
def test_load_own_checks_the_ids_of_both_lists(tmp_path, bad):
    from nslib import steward
    for key in ("confirmed", "confirmed_on_record"):
        with pytest.raises(UsageError):
            steward.load_own(findings(tmp_path, **{key: [bad]}), tmp_path)
    with pytest.raises(UsageError):
        steward.load_own(findings(tmp_path, confirmed_on_record="orchestrator-20261230T060000Z-ap01"), tmp_path)


# ------------------------------------------------------------------ docs, each once


def test_docs_say_it_once():
    orch = (SKILL / "roles" / "orchestrator.md").read_text()
    stew = (SKILL / "roles" / "steward.md").read_text()
    formats = (CORE / "docs" / "formats.md").read_text()
    cli = (CORE / "docs" / "cli.md").read_text()
    assert orch.count("--set option=<label>") == 1
    assert stew.count("Known limit: the tap itself is the orchestrator's word") == 1
    assert "`confirmed_on_record`" in stew
    assert formats.count("- **`option`.**") == 1 and "`confirmed_on_record`" in formats
    assert "no `--set option=<the tapped option's label>`" in cli and "gives an `option`" in cli
    assert "`confirmed_on_record`" in cli
