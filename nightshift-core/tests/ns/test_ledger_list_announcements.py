"""core-follow-ups T3 (acceptance check 5): `ledger list` shows an announcement event's action and id.

Other kinds keep the six summary fields only. Every value is made up.
"""
from nslib import ledger
from nslib.records import make_ctx, parse_time

ANN = "orchestrator-20261230T101500Z-f7k2"


def append(ns_root, kind, fields, source, now):
    ctx = make_ctx(root=str(ns_root), role="orchestrator", now=parse_time(now))
    return ledger.append(ctx, kind, factory=None, source=source, hash="c" * 64, fields=fields)[0]


def test_announcement_events_show_action_and_announcement(run, ns_root):
    sent = append(ns_root, "announcement", {"action": "sent", "announcement": ANN},
                  f"file:announcements/{ANN}/announcement.md", "2026-12-30T10:15:00Z")
    ended = append(ns_root, "announcement", {"action": "ended", "announcement": ANN},
                   "message:example-msg", "2026-12-30T11:00:00Z")
    code, out = run("ledger", "list", "--kind", "announcement")
    assert code == 0, out
    assert [(e["id"], e["action"], e["announcement"]) for e in out["events"]] == [
        (sent, "sent", ANN), (ended, "ended", ANN)]
    assert set(out["events"][0]) == {"id", "kind", "role", "factory", "written_at", "path", "action", "announcement"}


def test_other_kinds_keep_the_summary_fields_only(run, ns_root):
    append(ns_root, "announcement", {"action": "sent", "announcement": ANN},
           f"file:announcements/{ANN}/announcement.md", "2026-12-30T10:15:00Z")
    ctx = make_ctx(root=str(ns_root), role="dev-lead", now=parse_time("2026-12-30T10:20:00Z"))
    ledger.append(ctx, "intent", factory="development", source="pr:3@abc1234", hash="d" * 64,
                  fields={"effect_type": "merge_code_pr", "effect_key": "pr=3",
                          "approval": "orchestrator-20261230T100000Z-aaaa", "policy_hash": "e" * 64})
    code, out = run("ledger", "list")
    assert code == 0, out
    other = [e for e in out["events"] if e["kind"] != "announcement"]
    assert other and all(set(e) == {"id", "kind", "role", "factory", "written_at", "path"} for e in other)


def test_kinds_of_names_each_events_kind_or_none(run, ns_root):
    eid = append(ns_root, "announcement", {"action": "sent", "announcement": ANN},
                 f"file:announcements/{ANN}/announcement.md", "2026-12-30T10:15:00Z")
    missing = "orchestrator-20261230T120000Z-zz99"
    assert ledger.kinds_of(ns_root, [eid, missing]) == {eid: "announcement", missing: None}
