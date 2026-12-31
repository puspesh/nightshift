"""ledger append | list, and the library calls effects.py uses."""

import json
import sys
from pathlib import Path

import pytest

from nslib import Refused, UsageError, hashing, ledger, records
from nslib.records import join_front_matter, make_ctx, read

from ns_helpers import NOW, POLICY, agent, request_body, write_agents

CORE = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("path", sorted((CORE / "schemas/records").glob("*.json")), ids=lambda p: p.name)
def test_schema_examples_pass_the_required_check(path):
    sch = json.loads(path.read_text())
    for example in sch.get("examples", []):
        assert records.missing_fields(path.stem, example) == []


def make_request(ns_root, rid="dev-lead-20261230T100211Z-a7k2"):
    p = ns_root / "requests" / f"{rid}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(join_front_matter(request_body(id=rid)))
    return rid


def test_approval_by_orchestrator(run, ns_root):
    make_request(ns_root)
    code, out = run("--role", "orchestrator", "ledger", "append", "approval", "--factory", "development",
                    "--source", "card:dec_example1", "--hash", "c" * 64,
                    "--set", "request=dev-lead-20261230T100211Z-a7k2", "--set", "for=effect",
                    "--set", "approved_by=owner", "--set", "option=Approve")
    assert code == 0, out
    assert out["path"] == f"ledger/2026-12/{out['id']}.md"
    fields, _ = read(ns_root / out["path"])
    assert fields["kind"] == "approval" and fields["source"] == {"kind": "card", "id": "dec_example1"}
    assert fields["role"] == "orchestrator" and fields["factory"] == "development"
    assert fields["policy_hash"] == ledger.policy_hash(ns_root, "development")
    assert fields["written_at"] == NOW


def test_pr_and_url_sources():
    assert ledger.parse_source("pr:12@abc1234") == {"kind": "pr", "pr": 12, "commit": "abc1234"}
    assert ledger.parse_source("url:https://example.org/x") == {"kind": "url", "url": "https://example.org/x"}
    for bad in ("pr:12", "nope:1", "plain", "card:"):
        with pytest.raises(UsageError):
            ledger.parse_source(bad)


@pytest.mark.parametrize("kind", ["approval", "answer", "change", "hand-off", "withdrawn", "expired"])
def test_orchestrator_only_kinds(run, kind):
    code, out = run("--role", "dev-lead", "ledger", "append", kind, "--source", "card:x", "--hash", "c" * 64)
    assert code == 3 and "orchestrator" in out["error"]["message"]


@pytest.mark.parametrize("kind", ["intent", "done", "verified", "asked"])
def test_effect_and_asked_kinds_go_elsewhere(run, kind):
    code, out = run("--role", "orchestrator", "ledger", "append", kind, "--source", "card:x", "--hash", "c" * 64)
    assert code == 3


def test_unknown_kind_and_missing_field(run):
    code, out = run("--role", "orchestrator", "ledger", "append", "party", "--source", "card:x", "--hash", "c" * 64)
    assert code == 2
    code, out = run("--role", "orchestrator", "ledger", "append", "answer", "--source", "message:m1",
                    "--hash", "c" * 64, "--set", "answer=yes")
    assert code == 2 and "request" in out["error"]["message"]


def test_default_hashes(run, ns_root):
    make_request(ns_root)
    code, out = run("--role", "orchestrator", "ledger", "append", "answer", "--source", "message:m1",
                    "--set", "request=dev-lead-20261230T100211Z-a7k2", "--set", "answer=Use the blue one")
    assert code == 0, out
    assert read(ns_root / out["path"])[0]["hash"] == hashing.digest("Use the blue one")
    code, out = run("--role", "orchestrator", "ledger", "append", "withdrawn", "--source", "file:requests/x.md",
                    "--set", "request=dev-lead-20261230T100211Z-zzzz", "--set", "reason=gone")
    assert code == 4


def test_approval_needs_a_real_request_and_an_owner_source(run, ns_root):
    args = ["--role", "orchestrator", "ledger", "append", "approval", "--hash", "c" * 64,
            "--set", "for=effect", "--set", "approved_by=owner"]
    code, out = run(*args, "--source", "card:d1", "--set", "request=nope")
    assert code == 2
    code, out = run(*args, "--source", "card:d1", "--set", "request=dev-lead-20261230T100211Z-a7k2")
    assert code == 4
    make_request(ns_root)
    code, out = run(*args, "--source", "file:x.md", "--set", "request=dev-lead-20261230T100211Z-a7k2")
    assert code == 3
    code, out = run(*args, "--source", "card:d1", "--set", "request=dev-lead-20261230T100211Z-a7k2",
                    "--set", "option=Approve", "--set", "for=sometimes")
    assert code == 2 and "for=" in out["error"]["message"]
    code, out = run(*args, "--source", "pr:4@abc1234", "--set", "request=dev-lead-20261230T100211Z-a7k2")
    assert code == 0, out


def test_bad_ledger_file_is_named(run, ns_root):
    month = ns_root / "ledger" / "2026-12"
    month.mkdir(parents=True)
    (month / "x-20261230T100000Z-aaaa.md").write_text("---\nkind: answer\n  bad: indent\n---\n")
    code, out = run("ledger", "list")
    assert code == 1 and "x-20261230T100000Z-aaaa.md" in out["error"]["message"]
    (month / "x-20261230T100000Z-aaaa.md").write_text("no front matter at all\n")
    code, out = run("number", "rebuild")
    assert code == 1 and "no kind" in out["error"]["message"]


def test_library_append_for_effects(ns_root):
    ctx = make_ctx(ns_root, role="dev-lead")
    eid, path = ledger.append(ctx, "intent", factory="development", source={"kind": "pr", "pr": 3, "commit": "abc1234"},
                              hash="d" * 64, fields={"effect_type": "merge_code_pr", "effect_key": "pr-3",
                                                     "approval": "orchestrator-20261230T100000Z-aaaa",
                                                     "policy_hash": "e" * 64})
    fields, _ = read(path)
    assert fields["effect_id"] == eid and fields["policy_hash"] == "e" * 64
    did, _ = ledger.append(ctx, "done", factory="development", source="pr:3@abc1234", hash="d" * 64,
                           fields={"effect_type": "merge_code_pr", "effect_key": "pr-3", "effect_id": eid,
                                   "evidence": {"object_id": "abc1234"}, "policy_hash": "e" * 64})
    evs = ledger.events(ns_root, effect=eid)
    assert [e["kind"] for e in evs] == ["intent", "done"]
    assert evs[0]["path"].startswith("ledger/2026-12/") or evs[0]["path"].startswith("ledger/")
    with pytest.raises(UsageError):  # an intent needs approval or auto_policy
        ledger.append(ctx, "intent", factory="development", source="card:x", hash="d" * 64,
                      fields={"effect_type": "merge_code_pr", "effect_key": "pr-4", "policy_hash": "e" * 64})


def test_policy_hash_unknown_without_effective(ns_root, monkeypatch):
    import nslib
    monkeypatch.setitem(sys.modules, "nslib.effective", None)  # import fails
    monkeypatch.delattr(nslib, "effective", raising=False)
    ctx = make_ctx(ns_root, role="orchestrator")
    with pytest.raises(UsageError):
        ledger.append(ctx, "answer", factory=None, source="message:m", hash="c" * 64,
                      fields={"request": "orchestrator-20261230T100000Z-aaaa", "answer": "x"})
    eid, _ = ledger.append(ctx, "answer", factory=None, source="message:m", hash="c" * 64,
                           fields={"request": "orchestrator-20261230T100000Z-aaaa", "answer": "x",
                                   "policy_hash": POLICY})
    assert eid


def test_list_filters_and_order(run, ns_root):
    for t, req in (("2026-12-30T09:00:00Z", "r-20261230T090000Z-aaaa"), ("2026-12-29T09:00:00Z", "r-20261229T090000Z-bbbb"),
                   ("2027-01-02T09:00:00Z", "r-20270102T090000Z-cccc")):
        make_request(ns_root, req)
        code, out = run("--role", "orchestrator", "ledger", "append", "answer", "--source", "message:m",
                        "--set", f"request={req}", "--set", "answer=ok", now=t)
        assert code == 0, out
    code, out = run("ledger", "list")
    assert [e["written_at"] for e in out["events"]] == ["2026-12-29T09:00:00Z", "2026-12-30T09:00:00Z", "2027-01-02T09:00:00Z"]
    assert out["events"][2]["path"].startswith("ledger/2027-01/")
    code, out = run("ledger", "list", "--since", "2026-12-30T00:00:00Z", "--request", "r-20270102T090000Z-cccc")
    assert len(out["events"]) == 1
    code, out = run("ledger", "list", "--kind", "approval")
    assert out["events"] == []
