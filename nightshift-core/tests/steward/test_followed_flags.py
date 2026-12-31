"""core-follow-ups-4 T2: settled approval flags (acceptance checks 2 and 3).

A flag in ``steward run --from`` that names ``events`` takes them out of ``to_confirm`` and carries them as
``followed`` with the flag's request. The owner's ``answer`` lists them under ``settled`` in one report, then
drops them; a ``withdrawn ... joins <id>`` moves them to the joined request; ``expired`` or another withdrawal
puts them back in ``to_confirm`` with a flag; an id that isn't an approval or answer exits 2 (decision D2).
"""
import json
from pathlib import Path

import pytest

from steward_support import code_host, ctx, event

from nslib import UsageError, ledger, records, steward

ROOT = Path(__file__).resolve().parents[2]
WHAT = "Approvals cite a standing owner message, not an approval of that exact request"
RUN1, RUN2, RUN3 = "2026-12-30T07:00:00Z", "2026-12-31T07:00:00Z", "2027-01-01T07:00:00Z"


def approval(root, n, source="message:msg-1", now="2026-12-30T06:00:00Z"):
    return event(root, "approval", source=source, now=now, fields={
        "for": "merge", "request": f"dev-lead-20261229T09000{n}Z-ab0{n}", "approved_by": "owner"})


def own(tmp_path, name="own.md", **fields):
    p = tmp_path / name
    p.write_text("---\n" + records.dump_yaml(fields) + "---\n")
    return str(p)


def flag(events, what=WHAT):
    return {"check": "approvals", "what": what, "evidence": "read the cited messages", "factory": "dev",
            "events": events}


def run(root, now, from_=None):
    return steward.cli(["run"] + (["--from", from_] if from_ else []), ctx(root, now=now))


def latest(root):
    return json.loads((Path(root) / "steward" / "latest.json").read_text())


def report(root, out):
    return records.read(Path(root) / out["report"])


def close(root, kind, request, now, **fields):
    return event(root, kind, now=now, source="message:owner-1" if kind == "answer" else "file:x.md",
                 fields={"request": request, **fields})


@pytest.fixture
def two(project, tmp_path):
    """Two approvals the steward failed in step 1, named on one flag of the first run."""
    code_host(project, [])
    a, b = approval(project, 1), approval(project, 2)
    out = run(project, RUN1, own(tmp_path, flags=[flag([a, b])]))
    return project, tmp_path, a, b, out


def test_named_events_leave_to_confirm_and_are_followed_with_the_flags_request(two):
    root, _, a, b, out = two
    req = next(f["request"] for f in out["flags"] if f["what"] == WHAT)
    assert out["to_confirm"] == []
    assert out["followed"] == [{"event": a, "request": req}, {"event": b, "request": req}]
    fields, body = report(root, out)
    assert fields["followed"] == out["followed"] and fields["settled"] == []
    assert latest(root)["followed"] == out["followed"]
    assert "## Approvals followed through a request" in body and f"- {a}: request {req}" in body


def test_a_followed_event_is_never_flagged_again_as_still_unconfirmed(two):
    root, _, a, b, out = two
    out2 = run(root, RUN2)
    assert not [f for f in out2["flags"] if "still unconfirmed" in f["what"]]
    assert out2["to_confirm"] == [] and [f["event"] for f in out2["followed"]] == [a, b]


def test_silence_never_settles_them(two):
    root, _, a, b, out = two
    run(root, RUN2)
    out3 = run(root, RUN3)
    assert out3["settled"] == [] and [f["event"] for f in out3["followed"]] == [a, b]


def test_the_owners_answer_settles_them_in_one_report_then_drops_them(two):
    root, _, a, b, out = two
    req = out["followed"][0]["request"]
    ans = close(root, "answer", req, "2026-12-30T20:00:00Z", answer="these were all mine")
    out2 = run(root, RUN2)
    assert out2["settled"] == [{"event": a, "request": req, "answer": ans},
                               {"event": b, "request": req, "answer": ans}]
    assert out2["followed"] == [] and out2["to_confirm"] == []
    fields, body = report(root, out2)
    assert fields["settled"] == out2["settled"]
    assert "## Approvals settled" in body and f"- {a}: request {req}, answer {ans}" in body
    out3 = run(root, RUN3)
    assert out3["settled"] == [] and out3["followed"] == [] and out3["to_confirm"] == []


def test_a_withdrawal_that_joins_another_request_moves_them_there(two):
    root, _, a, b, out = two
    req = out["followed"][0]["request"]
    other = "orchestrator-20261230T100000Z-jn01"
    close(root, "withdrawn", req, "2026-12-30T20:00:00Z", reason=f"joins {other}")
    out2 = run(root, RUN2)
    assert out2["followed"] == [{"event": a, "request": other}, {"event": b, "request": other}]
    assert out2["settled"] == [] and out2["to_confirm"] == []
    # The joined request's answer settles them.
    ans = close(root, "answer", other, "2026-12-31T20:00:00Z", answer="fine")
    out3 = run(root, RUN3)
    assert [s["answer"] for s in out3["settled"]] == [ans, ans] and out3["followed"] == []


@pytest.mark.parametrize("kind, reason", [("expired", "past its deadline"), ("withdrawn", "no longer needed")])
def test_an_expiry_or_another_withdrawal_puts_them_back_with_a_flag(two, kind, reason):
    root, _, a, b, out = two
    req = out["followed"][0]["request"]
    close(root, kind, req, "2026-12-30T20:00:00Z", reason=reason)
    out2 = run(root, RUN2)
    assert out2["followed"] == [] and out2["settled"] == []
    assert [t["event"] for t in out2["to_confirm"]] == [a, b]
    first = ledger.events(root, kind="approval")[0]
    assert out2["to_confirm"][0] == {"event": a, "source": first["source"], "path": first["path"]}
    never = [f for f in out2["flags"] if f["what"] == f"approval {a} was never settled"]
    assert never and never[0]["request"] and kind in never[0]["evidence"]
    # Back in to_confirm, they are carried as any other: still unconfirmed on the next run is a flag.
    out3 = run(root, RUN3)
    assert any(f["what"] == f"approval {a} still unconfirmed after a second run" for f in out3["flags"])


def test_the_same_finding_on_a_later_run_joins_the_open_request_and_names_its_events(two):
    root, tmp_path, a, b, out = two
    req = out["followed"][0]["request"]
    c = approval(root, 3, now="2026-12-30T12:00:00Z")
    out2 = run(root, RUN2, own(tmp_path, "own2.md", flags=[flag([c])]))
    assert next(f["request"] for f in out2["flags"] if f["what"] == WHAT) == req  # joined, no new request
    assert out2["followed"] == [{"event": a, "request": req}, {"event": b, "request": req},
                                {"event": c, "request": req}]
    assert out2["to_confirm"] == []
    requests = [p for p in (Path(root) / "requests").glob("*.md")
                if records.read(p)[0].get("question", "").startswith(WHAT)]
    assert len(requests) == 1


def test_an_approval_still_to_confirm_from_last_run_can_be_named(project, tmp_path):
    """The 81 older approvals: carried in to_confirm, then named on the approvals flag, they leave it."""
    code_host(project, [])
    a = approval(project, 1)
    out = run(project, RUN1)
    assert [t["event"] for t in out["to_confirm"]] == [a]
    out2 = run(project, RUN2, own(tmp_path, flags=[flag([a])]))
    assert out2["to_confirm"] == [] and [f["event"] for f in out2["followed"]] == [a]
    assert not [f for f in out2["flags"] if "still unconfirmed" in f["what"]]


@pytest.mark.parametrize("bad", ["missing", "not-an-approval"])
def test_an_event_that_isnt_an_approval_or_answer_exits_2(project, tmp_path, bad):
    code_host(project, [])
    eid = "orchestrator-20261230T050000Z-zz99"
    if bad == "not-an-approval":
        eid = event(project, "expired", now="2026-12-30T05:00:00Z", fields={"request": "dev-lead-20261229T090000Z-ab00", "reason": "x"})
    with pytest.raises(UsageError) as e:
        run(project, RUN1, own(tmp_path, flags=[flag([eid])]))
    assert e.value.code == 2 and eid in str(e.value)
    with pytest.raises(UsageError):
        run(project, RUN1, own(tmp_path, "own2.md", flags=[flag("not-a-list")]))


def test_an_answer_event_can_be_named(project, tmp_path):
    code_host(project, [])
    ans = event(project, "answer", source="message:msg-9", now="2026-12-30T06:00:00Z",
                fields={"request": "dev-lead-20261229T090009Z-ab09", "answer": "yes"})
    out = run(project, RUN1, own(tmp_path, flags=[flag([ans])]))
    assert [f["event"] for f in out["followed"]] == [ans]


# --------------------------------------------------------------------------
# Check results, the schema and the docs (acceptance check 3)


def test_each_checks_result_is_listed_in_the_report(project, tmp_path):
    code_host(project, [])
    out = run(project, RUN1, own(tmp_path, checks=[
        {"check": "platform-schedules", "result": "skipped", "detail": "can't list scheduled tasks"}]))
    fields, body = report(project, out)
    names = [c["check"] for c in fields["checks"]]
    assert names[:len(steward.CHECKS)] == list(steward.CHECKS) and "platform-schedules" in names
    for c in fields["checks"]:
        assert c["result"] in ("pass", "flag", "skipped", "error")
        assert f"- {c['check']}: {c['result']}" in body


def test_the_schema_and_template_hold_followed_and_settled():
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(p.read_text()) for p in (ROOT / "schemas" / "records").glob("*.json")]
    reg = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((ROOT / "schemas" / "records" / "steward-report.json").read_text())
    v = jsonschema.Draft202012Validator(s, registry=reg)
    ex = s["examples"][0]
    v.validate(ex)
    assert ex["followed"] and ex["settled"] and "followed" not in s["required"]
    assert list(v.iter_errors({**ex, "followed": [{"event": ex["followed"][0]["event"]}]}))  # no request
    assert list(v.iter_errors({**ex, "settled": [{**ex["followed"][0]}]}))  # no answer
    template = (ROOT / "skill" / "nightshift-core" / "templates" / "records" / "steward-report.md").read_text()
    assert "\nfollowed: []" in template and "\nsettled: []" in template


def test_roles_formats_and_cli_describe_each_once():
    role = (ROOT / "skill" / "nightshift-core" / "roles" / "steward.md").read_text()
    for term in ("- **`events`** on a flag", "- **Results.**", "- **A card source with an `option`**"):
        assert role.count(term) == 1, term
    for result in ("`pass` (it ran and found nothing)", "`flag` (it ran and raised at least one flag)",
                   "`skipped` (it couldn't run for a stated, expected reason", "`error` (it failed to run"):
        assert role.count(result) == 1, result
    assert role.count("`followed`") == 1 and role.count("`settled`") == 1
    assert "Silence never settles one" in role
    formats = (ROOT / "docs" / "formats.md").read_text()
    assert formats.count("`followed` lists the approval or answer events a flag named") == 1
    assert formats.count("`settled` lists, in one report only") == 1
    cli = (ROOT / "docs" / "cli.md").read_text()
    sec = cli.split("`steward run [--since ISO] [--from FILE]`", 1)[1].split("\n`audit build`", 1)[0]
    assert "isn't an approval or answer event exits 2" in sec
    assert "`to_confirm`, `followed`, `settled`, `index`" in sec
