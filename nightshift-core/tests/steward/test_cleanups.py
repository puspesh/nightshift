"""The steward's cleanups check (plan steward-full, T6).

Old branches and draft PRs that no open task names go into one owner to-do;
the default and base branches are never listed; a code host without the
operations is a flag, never silence; and nothing is deleted. The code host is
the fake in fake_adapters/ (answers from code-host.json), never a network.
"""
import json

from steward_support import ADDRESS, DEV, commit, ctx, make_project, sha

from nslib import NotEnabled, records, steward

OLD = "2026-12-01T09:00:00Z"     # 29 days before NOW
RECENT = "2026-12-25T09:00:00Z"  # 5 days before NOW


def host(root, branches=(), drafts=(), commits=()):
    (root.parent / "code-host.json").write_text(json.dumps({
        "branches": {ADDRESS: list(branches)}, "drafts": {ADDRESS: list(drafts)},
        "commits": {ADDRESS: list(commits)}, "prs": {}}))


def calls(root):
    p = root.parent / "code-host-calls.json"
    return json.loads(p.read_text()) if p.is_file() else []


def branch(name, ch, when=OLD):
    return {"name": name, "sha": sha(ch), "last_commit_at": when}


def task(root, tid, stage="build"):
    p = root / "factories" / "dev" / "tasks" / (tid.replace("/", "__") + ".md")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\n{records.dump_yaml({'id': tid, 'factory': 'dev', 'title': 'A task', 'stage': stage, 'history': []})}---\n")


def only(root):
    checks, flags, _ = steward.run_checks(ctx(root), ["cleanups"])
    assert [c["check"] for c in checks] == ["cleanups"]
    return checks[0], flags


def test_old_branch_and_draft_with_no_open_task_are_one_request(project):
    host(project, branches=[branch("main", "1"), branch("spike/old-idea", "2"), branch("fresh", "3", RECENT)],
         drafts=[{"number": 7, "branch": "try/abandoned", "updated_at": OLD},
                 {"number": 8, "branch": "try/new", "updated_at": RECENT}],
         commits=[commit(sha("1"), [sha("0")], OLD)])
    entry, flags = only(project)
    assert entry["result"] == "flag" and len(flags) == 1
    what = flags[0]["what"]
    assert what.startswith("2 branch(es) and draft PR(s) older than 14 days with no open task: ")
    assert f"app: branch spike/old-idea (last commit {OLD})" in what
    assert f"app: draft PR 7 on try/abandoned (updated {OLD})" in what
    assert "branch main " not in what  # the default branch's tip
    assert "fresh" not in what and "try/new" not in what
    assert what.endswith("The owner deletes each by hand; no agent deletes them")
    assert flags[0]["factory"] == "dev"


def test_one_request_is_raised_and_a_second_run_reuses_it(project):
    host(project, branches=[branch("spike/old-idea", "2")], commits=[commit(sha("1"), [sha("0")], OLD)])
    c = ctx(project)
    _, flags, _ = steward.run_checks(c, ["cleanups"])
    assert steward.raise_requests(c, flags) == 1
    _, again, _ = steward.run_checks(ctx(project), ["cleanups"])
    assert steward.raise_requests(ctx(project), again) == 0
    reqs = sorted((project / "requests").glob("*.md"))
    assert len(reqs) == 1
    fields, _ = records.read(reqs[0])
    assert str(fields["topic"]).startswith("steward-cleanups-")
    assert flags[0]["request"] == again[0]["request"] == fields["id"]


def test_an_open_task_naming_the_branch_or_draft_keeps_it_quiet(project):
    task(project, "steward-full/v1/T6")
    task(project, "fix-login/v1/T2", stage="done")  # a done task names nothing
    host(project, branches=[branch("task/steward-full-t6", "2"), branch("task/fix-login-t2", "4")],
         drafts=[{"number": 9, "branch": "Task/Steward-Full-T6", "updated_at": OLD}],
         commits=[commit(sha("1"), [sha("0")], OLD)])
    entry, flags = only(project)
    assert [f["what"] for f in flags] == [
        f"1 branch(es) and draft PR(s) older than 14 days with no open task: app: branch task/fix-login-t2 "
        f"(last commit {OLD}). The owner deletes each by hand; no agent deletes them"]


def test_nothing_old_is_a_pass_and_needs_no_commit_log(project):
    host(project, branches=[branch("fresh", "3", RECENT)], drafts=[])
    entry, flags = only(project)
    assert (entry["result"], flags) == ("pass", [])
    assert [c[0] for c in calls(project)] == ["list-branches", "list-drafts"]


def test_the_default_and_base_branches_are_never_listed(project, monkeypatch):
    make_project(project, monkeypatch, {"dev": {**json.loads(json.dumps(DEV)), "tools": {
        "code": {"role": "code_host", "options": {"base_branch": {"app": "work"}}}}}})
    host(project, branches=[branch("main", "1"), branch("work", "5")], commits=[commit(sha("1"), [sha("0")], OLD)])
    entry, flags = only(project)
    assert (entry["result"], flags) == ("pass", [])


def test_a_code_host_without_the_operations_is_a_flag_never_silence(project, monkeypatch):
    def fake(ctx_, role, factory):
        if role != "code_host":
            return real(ctx_, role, factory)

        def call(argv):
            raise NotEnabled(f"code_host adapter fake has no {argv[0].replace('-', '_')} operation")
        return {"operations": []}, call

    real = steward.adapter
    monkeypatch.setattr(steward, "adapter", fake)
    entry, flags = only(project)
    assert entry["result"] == "flag"
    assert [f["what"] for f in flags] == ["can't run: code host has no list_branches",
                                          "can't run: code host has no list_drafts"]


def test_a_code_host_that_fails_is_a_flag(project):
    (project.parent / "code-host.json").write_text(json.dumps({"down": True}))
    _, flags = only(project)
    assert [f["what"] for f in flags] == ["couldn't list app's branches", "couldn't list app's drafts"]


def test_an_unreadable_task_store_lists_nothing(project, monkeypatch):
    host(project, branches=[branch("spike/old-idea", "2")])
    real = steward.adapter

    def fake(ctx_, role, factory):
        if role == "task_store":
            raise NotEnabled("no task store")
        return real(ctx_, role, factory)

    monkeypatch.setattr(steward, "adapter", fake)
    entry, flags = only(project)
    assert flags == [] and "task store can't be read" in entry["detail"]


def test_nothing_is_deleted(project):
    host(project, branches=[branch("spike/old-idea", "2")],
         drafts=[{"number": 7, "branch": "try/abandoned", "updated_at": OLD}],
         commits=[commit(sha("1"), [sha("0")], OLD)])
    only(project)
    assert {c[0] for c in calls(project)} <= {"list-branches", "list-drafts", "commit-log"}


def test_cleanups_is_a_named_check():
    assert "cleanups" in steward.CHECKS and "cleanups" in steward.RUNNERS
    assert steward.CLEANUP_AGE.days == 14
