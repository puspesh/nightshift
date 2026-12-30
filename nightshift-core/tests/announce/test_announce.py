"""S1 T2: ns.py announce (docs/cli.md, "announce"; plan announcements v2, acceptance checks 1 to 4)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from announce_support import CORE, NOW, Project, agent, thread
from nslib import records


@pytest.fixture
def p(ns_root, capsys):
    return Project(ns_root, capsys)


def schema_validator(name):
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    schemas = [json.loads(f.read_text()) for f in (CORE / "schemas" / "records").glob("*.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    s = json.loads((CORE / "schemas" / "records" / f"{name}.json").read_text())
    return jsonschema.Draft202012Validator(s, registry=registry)


# ---------------------------------------------------------------- 1. send

def test_send_writes_a_valid_record_and_a_sent_event(p):
    out = p.send("factory:acme", "urgent", "2026-12-31T10:00:00Z", "--holds", "merge_code_pr")
    fields, _ = records.read(p.root / out["path"])
    assert out["path"] == f"announcements/{out['id']}/announcement.md"
    assert fields["audience"] == "factory:acme" and fields["holds"] == ["merge_code_pr"]
    assert fields["request"] is None and fields["sent_at"] == NOW
    assert not records.missing_fields("announcement", fields)
    schema_validator("announcement").validate(fields)
    (ev,) = p.events()
    assert ev["id"] == out["event"] and ev["action"] == "sent" and ev["announcement"] == out["id"]
    assert ev["factory"] == "acme" and ev["source"] == {"kind": "file", "id": out["path"]}
    schema_validator("ledger-event").validate({k: v for k, v in ev.items() if k != "path"})


def test_send_lists_live_threads_in_the_audience(p):
    got = {(t["role"], t["thread"]) for t in p.send("factory:acme")["threads"]}
    # not the orchestrator (the sender), not the ended coder-9, not the other factory's lead
    assert got == {("acme-lead", thread(1)), ("coder-1", thread(2)), ("coder-2", thread(3)),
                   ("helper", "coordinator")}
    assert {t["role"] for t in p.send("role:coder-2")["threads"]} == {"coder-2"}
    assert p.root.joinpath("ledger").is_dir()


def test_sent_event_for_all_and_role_audiences_has_no_factory(p):
    p.send("all")
    p.send("role:coder-1")
    assert [e["factory"] for e in p.events()] == [None, None]


@pytest.mark.parametrize("args,code", [
    (["--audience", "everyone"], 2),
    (["--audience", "factory:Bad"], 2),
    (["--urgency", "soon"], 2),
    (["--expires", "tomorrow"], 2),
    (["--expires", "2026-12-31T10:00:00"], 2),  # no offset
    (["--holds", "Not A Type"], 2),
    (["--holds", "merge_code_pr", "--holds", "merge_code_pr"], 2),
    (["--request", "not-an-id"], 2),
    (["--audience", "factory:nosuch"], 4),
    (["--audience", "role:nobody"], 4),
    (["--audience", "role:coder-9"], 4),  # ended
    (["--request", "acme-lead-20261230T090000Z-zz99"], 4),
    (["--renews", "orchestrator-20261201T090000Z-zz99"], 4),
    (["--expires", "2026-12-30T09:59:59Z"], 1),
    (["--expires", NOW], 1),
    (["--expires", "2027-01-29T10:00:01Z"], 1),
    (["--holds", "launch_rocket"], 1),
])
def test_send_refusals(p, args, code):
    base = {"--audience": "all", "--text": "t", "--why": "w", "--urgency": "normal",
            "--expires": "2026-12-31T10:00:00Z"}
    extra = []
    for i in range(0, len(args), 2):
        if args[i] in base and args[i] not in [a for a in extra[::2]]:
            base[args[i]] = args[i + 1]
        else:
            extra += args[i:i + 2]
    argv = [x for kv in base.items() for x in kv] + extra
    got, out = p.run("orchestrator", "announce", "send", *argv)
    assert got == code, out
    assert not (p.root / "announcements").exists() and not p.events()


def test_send_allows_thirty_days_and_a_known_type(p):
    out = p.send("all", "normal", "2027-01-29T10:00:00Z", "--holds", "publish_post", "--holds", "merge_code_pr")
    assert records.read(p.root / out["path"])[0]["holds"] == ["publish_post", "merge_code_pr"]


@pytest.mark.parametrize("role", ["acme-lead", "coder-1", "steward", None])
def test_only_the_orchestrator_sends(p, role):
    got, out = p.run(role, "announce", "send", "--audience", "all", "--text", "t", "--why", "w",
                     "--urgency", "normal", "--expires", "2026-12-31T10:00:00Z")
    assert got == (3 if role else 2), out
    assert not p.events()


def test_send_with_a_request_and_a_renewal_chain(p):
    req = p.root / "requests" / "acme-lead-20261230T090000Z-req1.md"
    req.parent.mkdir()
    req.write_text("---\nid: acme-lead-20261230T090000Z-req1\n---\n")
    first = p.send("all", "normal", "2026-12-31T10:00:00Z", "--request", "acme-lead-20261230T090000Z-req1")
    assert records.read(p.root / first["path"])[0]["request"] == "acme-lead-20261230T090000Z-req1"
    prev, counts = first["id"], []
    for _ in range(3):
        out = p.send("all", "normal", "2026-12-31T10:00:00Z", "--renews", prev)
        counts.append(out["renewals"])
        prev = out["id"]
    assert counts == [1, 2, 3]  # a third renewal is allowed, and reported
    assert records.read(p.root / out["path"])[0]["renews"]


# ---------------------------------------------------------------- 2. list

def test_list_returns_exactly_the_active_announcements_for_a_role(p):
    to_all = p.send("all")["id"]
    to_factory = p.send("factory:acme")["id"]
    to_role = p.send("role:coder-1")["id"]
    p.send("factory:example-site")
    p.send("role:coder-2")
    expired = p.send("all", "normal", "2026-12-30T10:30:00Z")["id"]
    ended = p.send("factory:acme")["id"]
    assert p.run("orchestrator", "announce", "end", ended, "--source", "message:owner-msg-1")[0] == 0

    later = "2026-12-30T11:00:00Z"
    code, out = p.run("acme-lead", "announce", "list", "--for", "coder-1", now=later)
    assert code == 0
    assert {a["id"] for a in out["announcements"]} == {to_all, to_factory, to_role}
    item = out["announcements"][0]
    assert set(item) == {"id", "audience", "urgency", "text", "expires_at", "holds", "acked", "acks"}

    code, out = p.run("acme-lead", "announce", "list", "--for", "coder-1", "--all", now=later)
    states = {a["id"]: a["state"] for a in out["announcements"]}
    assert states == {to_all: "active", to_factory: "active", to_role: "active",
                      expired: "expired", ended: "ended"}


def test_list_defaults_to_the_caller_and_needs_a_known_role(p):
    p.send("role:coder-2")
    assert len(p.run("coder-2", "announce", "list")[1]["announcements"]) == 1
    assert p.run("coder-1", "announce", "list")[1]["announcements"] == []
    assert p.run("coder-1", "announce", "list", "--for", "nobody")[0] == 4
    assert p.run("coder-9", "announce", "list")[0] == 4  # ended
    assert p.run(None, "announce", "list")[0] == 2


def test_list_is_newest_first_with_ack_counts(p):
    a = p.send("all", now="2026-12-30T09:00:00Z")["id"]
    b = p.send("all")["id"]
    p.run("coder-1", "announce", "ack", a)
    p.run("coder-2", "announce", "ack", a)
    out = p.run("coder-1", "announce", "list")[1]["announcements"]
    assert [x["id"] for x in out] == [b, a]
    assert (out[1]["acked"], out[1]["acks"]) == (True, 2)
    assert (out[0]["acked"], out[0]["acks"]) == (False, 0)


# ---------------------------------------------------------------- 3. ack

def ack_files(p, aid):
    return sorted(f.name for f in (p.root / "announcements" / aid / "acks").glob("*.md"))


def test_ack_writes_one_file_per_thread(p):
    aid = p.send("all")["id"]
    code, out = p.run("coder-1", "announce", "ack", aid)
    assert code == 0 and out["written"] is True
    assert out["path"] == f"announcements/{aid}/acks/{thread(2)}.md"
    fields, _ = records.read(p.root / out["path"])
    assert fields["thread"] == thread(2) and fields["role"] == "coder-1" and fields["read_at"] == NOW
    schema_validator("ack").validate(fields)
    p.run("coder-2", "announce", "ack", aid)
    assert ack_files(p, aid) == [f"{thread(2)}.md", f"{thread(3)}.md"]


def test_a_second_ack_by_the_same_thread_changes_nothing(p):
    aid = p.send("all")["id"]
    first = p.run("coder-1", "announce", "ack", aid)[1]
    before = (p.root / first["path"]).read_bytes()
    code, out = p.run("coder-1", "announce", "ack", aid, now="2026-12-30T12:00:00Z")
    assert code == 0 and out["written"] is False and out["path"] == first["path"]
    assert (p.root / first["path"]).read_bytes() == before


def test_two_agents_of_one_role_write_two_files(p):
    """A role's thread is replaced (a new agent takes the role): the new thread acks in its own file."""
    aid = p.send("all")["id"]
    p.run("acme-lead", "announce", "ack", aid)
    agents = [a if a["role"] != "acme-lead" else {**a, "thread": thread(7)}
              for a in json.loads((p.root / "status" / "agents.json").read_text())["agents"]]
    p.set_agents(agents)
    out = p.run("acme-lead", "announce", "list")[1]["announcements"]
    assert out[0]["acked"] is False and out[0]["acks"] == 1
    assert p.run("acme-lead", "announce", "ack", aid)[1]["written"] is True
    assert ack_files(p, aid) == [f"{thread(1)}.md", f"{thread(7)}.md"]


def test_roles_without_a_thread_id_ack_under_their_role_name(p):
    """The coordinator route word and a missing thread both name the file by role, never 'coordinator'."""
    agents = json.loads((p.root / "status" / "agents.json").read_text())["agents"]
    p.set_agents(agents + [agent("triage", "worker", "acme", None)])
    aid = p.send("all")["id"]
    for role in ("orchestrator", "helper", "triage"):
        code, out = p.run(role, "announce", "ack", aid)
        assert code == 0 and out["written"], out
        fields, _ = records.read(p.root / out["path"])
        assert fields["thread"] == role
        schema_validator("ack").validate(fields)
    assert ack_files(p, aid) == ["helper.md", "orchestrator.md", "triage.md"]
    assert "coordinator.md" not in ack_files(p, aid)


def test_ack_refusals(p):
    aid = p.send("all")["id"]
    assert p.run("coder-1", "announce", "ack", "orchestrator-20261230T090000Z-zz99")[0] == 4
    assert p.run("nobody", "announce", "ack", aid)[0] == 4
    assert p.run("coder-1", "announce", "ack", "../x")[0] == 2
    assert p.run("coder-1", "announce", "ack")[0] == 2


# ---------------------------------------------------------------- 4. due

def due(p, now):
    code, out = p.run("orchestrator", "announce", "due", now=now)
    assert code == 0, out
    return ({(d["announcement"], d["role"]) for d in out["resend"]},
            {(d["announcement"], d["role"]) for d in out["flags"]})


def test_due_resends_then_flags_unacked_urgent_threads(p):
    urgent = p.send("factory:acme", "urgent")["id"]
    p.send("factory:acme", "normal")
    p.run("coder-1", "announce", "ack", urgent)
    p.run("helper", "announce", "ack", urgent)
    unacked = {(urgent, "acme-lead"), (urgent, "coder-2")}

    assert due(p, "2026-12-30T10:14:59Z") == (set(), set())
    assert due(p, "2026-12-30T10:15:00Z") == (unacked, set())
    code, out = p.run("orchestrator", "announce", "resent", urgent, now="2026-12-30T10:16:00Z")
    assert code == 0 and [e["action"] for e in p.events()][-1] == "resent"
    assert due(p, "2026-12-30T10:30:59Z") == (set(), set())
    assert due(p, "2026-12-30T10:31:00Z") == (set(), unacked)
    p.run("coder-2", "announce", "ack", urgent)
    p.run("acme-lead", "announce", "ack", urgent)
    assert due(p, "2026-12-30T10:40:00Z") == (set(), set())


def test_due_skips_ended_and_expired_and_is_the_orchestrators(p):
    a = p.send("all", "urgent")["id"]
    p.send("all", "urgent", "2026-12-30T10:20:00Z")
    p.run("orchestrator", "announce", "end", a, "--source", "message:owner-msg-1")
    assert due(p, "2026-12-30T10:30:00Z") == (set(), set())
    assert p.run("acme-lead", "announce", "due")[0] == 3


# ---------------------------------------------------------------- resent and end

def test_resent_and_end_refusals(p):
    aid = p.send("all", "urgent", "2026-12-30T12:00:00Z")["id"]
    nosuch = "orchestrator-20261230T090000Z-zz99"
    assert p.run("acme-lead", "announce", "resent", aid)[0] == 3
    assert p.run("acme-lead", "announce", "end", aid, "--source", "message:m1")[0] == 3
    assert p.run("orchestrator", "announce", "resent", nosuch)[0] == 4
    assert p.run("orchestrator", "announce", "end", nosuch, "--source", "message:m1")[0] == 4
    assert p.run("orchestrator", "announce", "end", aid)[0] == 2
    assert p.run("orchestrator", "announce", "end", aid, "--source", "nonsense")[0] == 2
    assert p.run("orchestrator", "announce", "resent", aid, now="2026-12-30T12:00:00Z")[0] == 3  # expired
    code, out = p.run("orchestrator", "announce", "end", aid, "--source", "message:m1")
    assert code == 0
    ended = [e for e in p.events() if e["action"] == "ended"]
    assert ended[0]["source"] == {"kind": "message", "id": "m1"} and ended[0]["id"] == out["event"]
    assert p.run("orchestrator", "announce", "end", aid, "--source", "message:m1")[0] == 3
    assert p.run("orchestrator", "announce", "resent", aid)[0] == 3


def test_unknown_subcommand(p):
    assert p.run("orchestrator", "announce")[0] == 2
    assert p.run("orchestrator", "announce", "shout")[0] == 2


def test_ns_dispatches_announce_to_its_module():
    import ns
    assert ns.TABLE["announce"] == "nslib.announce"


def test_a_thread_of_another_form_is_refused_not_filed_under_the_role(p):
    agents = json.loads((p.root / "status" / "agents.json").read_text())["agents"]
    p.set_agents(agents + [agent("odd", "worker", "acme", "thread-42")])
    aid = p.send("all")["id"]
    code, out = p.run("odd", "announce", "ack", aid)
    assert code == 1 and "odd" in out["error"]["message"], out
    assert not (p.root / "announcements" / aid / "acks").exists()


def test_end_checks_the_role_before_the_source(p):
    aid = p.send("all")["id"]
    assert p.run("acme-lead", "announce", "end", aid, "--source", "nonsense")[0] == 3
    assert p.run("orchestrator", "announce", "end", aid, "--source", "nonsense")[0] == 2
