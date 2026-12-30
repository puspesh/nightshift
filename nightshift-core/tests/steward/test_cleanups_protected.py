"""The cleanups check never names a protected branch (plan steward-full v3, T11, decision D3).

A protected branch is the repo's default branch (from the code host's commit_log) or a base branch in
the factory's code host tool options. It is never listed, whatever else can or can't be read; when
the default branch can't be read, nothing in that repo is listed and a "can't run" flag names it.
"""
import json

from steward_support import DEV, commit, make_project, sha
from test_cleanups import OLD, RECENT, branch, calls, host, only

from nslib import NotFound, steward

TIP = [commit(sha("1"), [sha("0")], OLD)]
CANT = "can't run: app's default branch can't be read"


def whats(flags):
    return [f["what"] for f in flags]


def with_base(project, monkeypatch, base="work"):
    make_project(project, monkeypatch, {"dev": {**json.loads(json.dumps(DEV)), "tools": {
        "code": {"role": "code_host", "options": {"base_branch": {"app": base}}}}}})


def test_the_default_branch_with_a_readable_tip_is_never_listed(project):
    host(project, branches=[branch("main", "1"), branch("spike/old", "2")], commits=TIP)
    _, flags = only(project)
    assert len(flags) == 1 and "branch spike/old " in flags[0]["what"]
    assert "branch main " not in flags[0]["what"]


def test_the_default_branch_is_known_by_its_name_too(project, monkeypatch):
    """A default branch whose listed sha differs from the tip (it moved between the two reads)."""
    host(project, branches=[branch("trunk", "9"), branch("spike/old", "2")], commits=TIP)
    real = steward.adapter

    def fake(ctx_, role, factory):
        man, call = real(ctx_, role, factory)
        if role != "code_host":
            return man, call

        def named(argv):
            out = call(argv)
            return {**out, "branch": "trunk"} if argv[0] == "commit-log" else out
        return man, named

    monkeypatch.setattr(steward, "adapter", fake)
    _, flags = only(project)
    assert len(flags) == 1 and "trunk" not in flags[0]["what"] and "spike/old" in flags[0]["what"]


def test_an_unreadable_default_tip_lists_nothing_and_flags_the_repo(project):
    host(project, branches=[branch("main", "1"), branch("spike/old", "2")],
         drafts=[{"number": 7, "branch": "try/abandoned", "updated_at": OLD}], commits=[])
    entry, flags = only(project)
    assert entry["result"] == "flag"
    assert whats(flags) == [CANT]
    assert "nothing in app was listed" in flags[0]["evidence"] and flags[0]["factory"] == "dev"


def test_a_code_host_error_reading_the_default_lists_nothing(project, monkeypatch):
    host(project, branches=[branch("main", "1"), branch("spike/old", "2")], commits=TIP)
    real = steward.adapter

    def fake(ctx_, role, factory):
        man, call = real(ctx_, role, factory)
        if role != "code_host":
            return man, call

        def failing(argv):
            if argv[0] == "commit-log":
                raise NotFound("no such branch")
            return call(argv)
        return man, failing

    monkeypatch.setattr(steward, "adapter", fake)
    _, flags = only(project)
    assert whats(flags) == [CANT]


def test_a_base_branch_from_the_tool_options_is_never_listed(project, monkeypatch):
    with_base(project, monkeypatch)
    host(project, branches=[branch("main", "1"), branch("work", "5"), branch("spike/old", "2")],
         drafts=[{"number": 4, "branch": "work", "updated_at": OLD}], commits=TIP)
    _, flags = only(project)
    assert len(flags) == 1
    assert "work" not in flags[0]["what"] and "spike/old" in flags[0]["what"]


def test_a_base_branch_alone_needs_no_default_read(project, monkeypatch):
    """Only protected branches are old: nothing to list, so the default isn't read and nothing is flagged."""
    with_base(project, monkeypatch)
    host(project, branches=[branch("work", "5")], commits=[])
    entry, flags = only(project)
    assert (entry["result"], flags) == ("pass", [])
    assert "commit-log" not in [c[0] for c in calls(project)]


def test_a_base_branch_is_kept_even_when_the_default_cant_be_read(project, monkeypatch):
    with_base(project, monkeypatch)
    host(project, branches=[branch("work", "5"), branch("spike/old", "2")], commits=[])
    _, flags = only(project)
    assert whats(flags) == [CANT]
    assert "work" not in flags[0]["what"] + flags[0]["evidence"]


def test_an_old_unprotected_branch_is_still_listed(project, monkeypatch):
    with_base(project, monkeypatch)
    host(project, branches=[branch("main", "1"), branch("work", "5"), branch("spike/old", "2"),
                            branch("fresh", "3", RECENT)], commits=TIP)
    _, flags = only(project)
    assert whats(flags) == [
        f"1 branch(es) and draft PR(s) older than 14 days with no open task: app: branch spike/old "
        f"(last commit {OLD}). The owner deletes each by hand; no agent deletes them"]
