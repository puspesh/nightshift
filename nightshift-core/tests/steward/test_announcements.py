"""The steward's announcement findings (plan announcements v2, "Who reads, when"; acceptance check 7).

Three findings, each with a fixture that trips it and one that doesn't: an urgent announcement
still unacked after its resend, a chain renewed more than twice, and an announcement for a factory
nightshift.yaml no longer lists. The clock is fixed: sends at 06:00, the steward runs at 07:00.
"""
import json

import pytest

from steward_support import NOW, agent, ctx

from nslib import announce, records, steward

SENT = "2026-12-30T06:00:00Z"
EXPIRES = "2027-01-05T00:00:00Z"


@pytest.fixture
def p(project):
    """The steward project with distinct threads, plus two coders in factory dev and one ended."""
    agents = [agent("orchestrator", "orchestrator", lead_number=1), agent("steward", "steward", lead_number=1),
              agent("dev-lead", "lead", "dev", lead_number=1), agent("coder-1", "worker", "dev"),
              agent("coder-2", "worker", "dev"), agent("coder-9", "worker", "dev")]
    for n, a in enumerate(agents):
        a["thread"] = "coordinator" if a["role"] == "orchestrator" else f"cmsg_01Example{n:04d}"
    agents[-1]["state"] = "archived"
    (project / "status" / "agents.json").write_text(json.dumps({"skill": "0.1.0", "written_at": NOW,
                                                                 "agents": agents}))
    return project


def at(root, when, role="orchestrator"):
    return ctx(root, role=role, now=when)


def send(root, audience="factory:dev", urgency="urgent", when=SENT, renews=None):
    return announce.send(at(root, when), audience=audience, text="Hold merges.", why="A check is running.",
                         urgency=urgency, expires=EXPIRES, renews=renews)["id"]


def ack(root, aid, role, when=SENT):
    announce.ack(at(root, when, role), aid)


def check(root, now=NOW):
    checks, flags, _ = steward.run_checks(ctx(root, now=now), ["announcements"])
    assert [c["check"] for c in checks] == ["announcements"]
    return checks[0], flags


# --------------------------------------------------------------------------
# 1. an urgent announcement still unacked after its resend
# --------------------------------------------------------------------------

def test_an_urgent_announcement_unacked_after_its_resend_is_a_flag(p):
    aid = send(p)
    ack(p, aid, "dev-lead")
    announce.resent(at(p, "2026-12-30T06:20:00Z"), aid)
    ack(p, aid, "coder-1", "2026-12-30T06:25:00Z")
    entry, flags = check(p)
    assert entry["result"] == "flag"
    assert [f["what"] for f in flags] == [f"urgent announcement {aid} still unacked after its resend"]
    # only the live thread that hasn't acked: not the ended coder-9, not the orchestrator that sent it
    assert "coder-2 (cmsg_01Example0004)" in flags[0]["evidence"]
    assert "coder-1" not in flags[0]["evidence"] and "coder-9" not in flags[0]["evidence"]
    assert flags[0]["factory"] == "dev"


def test_an_unacked_urgent_announcement_is_no_flag_before_its_resend_is_due(p):
    aid = send(p)
    assert check(p)[1] == []  # not resent yet: the orchestrator's `announce due` covers it
    announce.resent(at(p, "2026-12-30T06:50:00Z"), aid)
    assert check(p)[1] == []  # resent 10 minutes ago
    assert len(check(p, "2026-12-30T07:05:00Z")[1]) == 1


def test_acked_normal_ended_and_expired_announcements_are_no_flag(p):
    done = send(p)
    announce.resent(at(p, "2026-12-30T06:20:00Z"), done)
    for role in ("dev-lead", "coder-1", "coder-2"):
        ack(p, done, role)
    normal = send(p, urgency="normal")
    announce.resent(at(p, "2026-12-30T06:20:00Z"), normal)  # not something the orchestrator does; still no flag
    gone = send(p)
    announce.resent(at(p, "2026-12-30T06:20:00Z"), gone)
    announce.end(at(p, "2026-12-30T06:30:00Z"), gone, "message:msg-1")
    entry, flags = check(p)
    assert (entry["result"], flags) == ("pass", [])
    assert check(p, "2027-01-06T00:00:00Z")[0]["detail"] == "no active announcement"


# --------------------------------------------------------------------------
# 2. a chain renewed more than twice
# --------------------------------------------------------------------------

def test_a_chain_renewed_twice_is_no_flag(p):
    a = send(p, urgency="normal")
    b = send(p, urgency="normal", renews=a, when="2026-12-30T06:01:00Z")
    send(p, urgency="normal", renews=b, when="2026-12-30T06:02:00Z")
    assert check(p)[1] == []


def test_a_third_renewal_is_one_flag_on_the_newest(p):
    chain = [send(p, urgency="normal")]
    for minute in (1, 2, 3):
        chain.append(send(p, urgency="normal", renews=chain[-1], when=f"2026-12-30T06:0{minute}:00Z"))
    entry, flags = check(p)
    assert entry["result"] == "flag"
    assert [f["what"] for f in flags] == [f"announcement {chain[-1]} ends a chain renewed 3 times"]
    assert f"renews {chain[-2]}" in flags[0]["evidence"] and flags[0]["factory"] == "dev"


# --------------------------------------------------------------------------
# 3. an announcement for a factory nightshift.yaml no longer lists
# --------------------------------------------------------------------------

def test_an_announcement_for_a_factory_no_longer_listed_is_a_flag(p):
    aid = send(p, urgency="normal")
    other = send(p, audience="all", urgency="normal")
    assert check(p)[1] == []
    text = (p / "nightshift.yaml").read_text()
    (p / "nightshift.yaml").write_text(text.replace("factories: [dev]", "factories: []"))
    entry, flags = check(p)
    assert [f["what"] for f in flags] == [f"announcement {aid} is for factory dev, which nightshift.yaml no longer lists"]
    assert "factory" not in flags[0] and other not in json.dumps(flags)


# --------------------------------------------------------------------------
# steward run carries them like any other check
# --------------------------------------------------------------------------

def test_steward_run_runs_the_announcement_check_and_raises_a_request(p, monkeypatch):
    for name in (n for n in steward.CHECKS if n != "announcements"):  # only this check matters here; the others have their own tests
        monkeypatch.setitem(steward.RUNNERS, name, lambda c, ns, since: ({"result": "pass"}, [], {}))
    monkeypatch.setattr(steward, "work_proposals", lambda c: ([], []))  # its own tests: tests/steward/test_proposals.py
    aid = send(p)
    announce.resent(at(p, "2026-12-30T06:20:00Z"), aid)
    out = steward.run(ctx(p))
    assert [f["check"] for f in out["flags"]] == ["announcements"] and out["flags"][0]["request"]
    latest = records.read_json(p / "steward" / "latest.json", {})
    assert "announcements" in [c["check"] for c in latest["checks"]]
    again = steward.run_checks(ctx(p, now="2026-12-30T08:00:00Z"), ["announcements"])[1]
    assert steward._topic(again[0]) == steward._topic(out["flags"][0])  # a later run joins the same request
