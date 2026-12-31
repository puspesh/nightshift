"""A bad thread value in status/agents.json (core-follow-ups T2, acceptance check 3).

announce due and announce list skip an entry whose thread is neither a thread id nor the route
word, name it in `bad_thread`, and still answer for the rest of the audience.
"""
from __future__ import annotations

import pytest

from announce_support import AGENTS, Project, agent


@pytest.fixture
def p(ns_root, capsys):
    return Project(ns_root, capsys)


LATER = "2026-12-30T10:20:00Z"  # past the 15-minute resend time


def with_bad(p, value="somewhere-else"):
    p.set_agents(AGENTS + [agent("coder-3", "worker", "acme", value)])


@pytest.mark.parametrize("value", ["somewhere-else", "Coordinator", "thread_01X", 7])
def test_due_skips_a_bad_thread_and_handles_the_rest(p, value):
    with_bad(p, value)
    sent = p.send("factory:acme", "urgent")
    assert "coder-3" not in {t["role"] for t in sent["threads"]}  # send skips it too
    code, out = p.run("orchestrator", "announce", "due", now=LATER)
    assert code == 0, out
    assert out["bad_thread"] == ["coder-3"]
    roles = {r["role"] for r in out["resend"]}
    assert roles == {"acme-lead", "coder-1", "coder-2", "helper"}  # the rest of the audience, the route word included


def test_due_reports_no_bad_thread_when_all_are_good(p):
    p.send("factory:acme", "urgent")
    code, out = p.run("orchestrator", "announce", "due", now=LATER)
    assert code == 0 and out["bad_thread"] == []


def test_a_bad_thread_outside_the_audience_is_not_reported(p):
    p.set_agents(AGENTS + [agent("site-coder", "worker", "example-site", "somewhere-else")])
    p.send("factory:acme", "urgent")
    code, out = p.run("orchestrator", "announce", "due", now=LATER)
    assert code == 0 and out["bad_thread"] == []


def test_list_for_a_role_with_a_bad_thread_names_it_and_does_not_fail(p):
    with_bad(p)
    aid = p.send("factory:acme")["id"]
    code, out = p.run("coder-3", "announce", "list")
    assert code == 0, out
    assert out["bad_thread"] == ["coder-3"]
    (item,) = out["announcements"]
    assert item["id"] == aid and item["acked"] is None  # whether it acked is unknown
    code, out = p.run("orchestrator", "announce", "list", "--for", "coder-1")
    assert code == 0 and out["bad_thread"] == [] and out["announcements"][0]["acked"] is False


def test_the_rest_still_ack_and_are_counted(p):
    with_bad(p)
    aid = p.send("factory:acme", "urgent")["id"]
    for role in ("acme-lead", "coder-1", "coder-2", "helper"):
        assert p.run(role, "announce", "ack", aid)[0] == 0
    code, out = p.run("orchestrator", "announce", "due", now=LATER)
    assert code == 0 and out["resend"] == [] and out["bad_thread"] == ["coder-3"]


def test_existing_route_word_rows_are_left_as_they_are(p):
    # helper (a worker) holds the route word from before the guard: it is no bad thread.
    p.send("factory:acme", "urgent")
    code, out = p.run("orchestrator", "announce", "due", now=LATER)
    assert "helper" in {r["role"] for r in out["resend"]} and out["bad_thread"] == []
