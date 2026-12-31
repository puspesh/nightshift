"""Core follow-ups 5, T3 (acceptance check 3): proposals stay in scope and on the base branch,
a merge without ``short`` warns, and plans-store explains tasks of older plan versions.

All data here is made up. The code host is a fake that answers in the test.
"""
import json
import sys
from pathlib import Path

import pytest

from steward_support import ADDRESS, DEV, NOW, ctx, make_project

from nslib import UsageError, records, report, steward
from nslib.proposals import in_scope, scope_of

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "effects"))
from effects_support import HASH_A, Project, fake_adapter, ledger  # noqa: E402,F401 (fake_adapter: a fixture)

BASE = "next"  # the factory's base branch for the repo


class Search:
    """The code host's search-code: answers from a list; ``branches`` is what it can search (None: any)."""

    def __init__(self, lines=(), branches=None, says_branch=True):
        self.lines, self.branches, self.says_branch, self.calls = list(lines), branches, says_branch, []

    def install(self, monkeypatch):
        real = steward.adapter

        def routed(c, role, factory):
            man, call = real(c, role, factory)

            def answer(argv):
                if argv[0] != "search-code":
                    return call(argv)
                self.calls.append(list(argv))
                branch = argv[argv.index("--branch") + 1] if "--branch" in argv else None
                if branch is not None and self.branches is not None and branch not in self.branches:
                    raise UsageError("code search-code: unrecognized arguments: --branch")  # as an adapter without it
                q = argv[argv.index("--query") + 1]
                out = {"matches": [m for m in self.lines if q in m["text"]], "truncated": False}
                if branch and self.says_branch:
                    out["branch"] = branch
                return out

            return man, answer

        monkeypatch.setattr(steward, "adapter", routed)
        return self


def line(path, n, text):
    return {"path": path, "line": n, "text": text}


def setup(root, monkeypatch, scope=("src/**",), area_scope=None, base=None):
    dev = json.loads(json.dumps(DEV))
    dev["scope"] = {"app": list(scope)}
    if area_scope is not None:
        dev["areas"] = [{"name": "docs", "lead": "dev-lead", "scope": {"app": list(area_scope)}}]
    if base:
        dev["tools"] = {"code": {"role": "code_host", "options": {"base_branch": {"app": base}}}}
    make_project(root, monkeypatch, {"dev": dev})
    (root.parent / "code-host.json").write_text(json.dumps({"commits": {ADDRESS: []}, "prs": {ADDRESS: {}}}))
    return root


def run(root, now=NOW):
    (root / "steward" / ".started").unlink(missing_ok=True)
    return steward.cli(["run"], ctx(root, now=now))


def origins(root):
    base = root / "factories" / "dev" / "intake"
    return sorted(records.read(p)[0]["fields"]["origin"] for p in base.glob("*.md")) if base.is_dir() else []


LINES = [line("src/login.py", 12, "# TODO: lock the account"), line("docs/guide.md", 3, "TODO: a picture"),
         line("other/tool.py", 7, "# FIXME: rounding"), line("../outside.py", 1, "# TODO: never")]


# --------------------------------------------------------------------------
# Work proposals: scope and base branch (scope item 5)
# --------------------------------------------------------------------------

def test_a_todo_outside_the_factorys_scope_is_never_filed(ns_root, monkeypatch):
    root = setup(ns_root, monkeypatch)
    Search(LINES).install(monkeypatch)
    out = run(root)
    assert origins(root) == ["app:src/login.py:12"]
    assert [p["source"]["ref"] for p in out["proposals"]] == ["app:src/login.py:12"]


def test_an_areas_scope_counts_too(ns_root, monkeypatch):
    root = setup(ns_root, monkeypatch, area_scope=["docs/**"])
    Search(LINES).install(monkeypatch)
    run(root)
    assert origins(root) == ["app:docs/guide.md:3", "app:src/login.py:12"]


def test_the_search_runs_on_the_base_branch(ns_root, monkeypatch):
    root = setup(ns_root, monkeypatch, base=BASE)
    fake = Search(LINES, branches=[BASE]).install(monkeypatch)
    out = run(root)
    assert fake.calls == [["search-code", "--repo", ADDRESS, "--query", m, "--branch", BASE] for m in ("TODO", "FIXME")]
    assert origins(root) == ["app:src/login.py:12"]
    assert out["standing"] == []


@pytest.mark.parametrize("fake", [Search(LINES, branches=[]), Search(LINES, branches=None, says_branch=False)],
                         ids=["refuses-the-branch", "answers-for-another-branch"])
def test_a_todo_off_the_base_branch_is_never_filed(ns_root, monkeypatch, fake):
    root = setup(ns_root, monkeypatch, base=BASE)
    fake.calls = []
    fake.install(monkeypatch)
    out = run(root)
    assert origins(root) == [] and out["proposals"] == []
    [s] = out["standing"]
    assert s["what"] == f"can't search app on its base branch {BASE}" and s["new"] is True
    assert not any(f["check"] == "proposals" for f in out["flags"])  # nothing for the owner to answer


def test_the_base_branch_flag_is_shown_once_then_the_day_is_quiet(ns_root, monkeypatch):
    root = setup(ns_root, monkeypatch, base=BASE)
    Search(LINES, branches=[]).install(monkeypatch)
    first = run(root)
    assert first["standing"][0]["new"] is True
    rep = report.cli(["daily"], ctx(root))
    _, body = records.read(root / rep["path"])
    assert f"the steward can't search app on its base branch {BASE} (shown once" in body
    # The next day: the same flag, unchanged, is kept in the steward's report only.
    second = run(root, now="2026-12-31T07:00:00Z")
    assert second["standing"] == [{**first["standing"][0], "new": False}]
    latest = json.loads((root / "steward" / "latest.json").read_text())
    assert latest["standing"][0]["new"] is False and not any(f["check"] == "proposals" for f in latest["flags"])
    rep = report.cli(["daily"], ctx(root, now="2026-12-31T07:30:00Z"))
    _, body = records.read(root / rep["path"])
    assert "base branch" not in body  # a quiet day end to end: tests/e2e/test_e2e_report.py
    # A changed one (another reason) is shown again.
    latest["standing"][0]["evidence"] = "an older reason"
    (root / "steward" / "latest.json").write_text(json.dumps(latest))
    assert run(root, now="2027-01-01T07:00:00Z")["standing"][0]["new"] is True


def test_in_scope_reads_globs_and_refuses_odd_paths():
    assert in_scope("src/a/b.py", ["src/**"]) and in_scope("README.md", ["*.md"])
    assert not in_scope("srcx/a.py", ["src/**"]) and not in_scope("a/../src/x.py", ["**"])
    assert not in_scope("/etc/x", ["**"]) and not in_scope("src/*.py", ["src/**"]) and not in_scope("", ["**"])
    rules = {"scope": {"app": ["src/**"]}, "areas": [{"scope": {"app": ["docs/**", "src/**"]}}, "junk"]}
    assert scope_of(rules, "app") == ["src/**", "docs/**"] and scope_of(rules, "other") == []


# --------------------------------------------------------------------------
# effect done on a merge without short (scope item 6)
# --------------------------------------------------------------------------

KEY = "pr=42,head_commit=9f8e7d6,repo=app"


def merge_intent(p):
    return p.run("dev-lead", "intent", "merge_code_pr", "--factory", "dev", "--key", KEY,
                 "--content-hash", HASH_A, "--approval", p.approval())["intent"]


def test_a_merge_without_short_warns(ns_root, fake_adapter):
    p = Project(ns_root)
    out = p.run("dev-lead", "done", merge_intent(p), "--set", "url=https://code.example/pr/42")
    assert "no short" in out["warning"] and "plain words" in out["warning"]
    assert ledger.events(p.root, kind="done")[0]["evidence"] == {"url": "https://code.example/pr/42"}  # still written


def test_a_merge_with_short_and_task_is_quiet(ns_root, fake_adapter):
    p = Project(ns_root)
    out = p.run("dev-lead", "done", merge_intent(p), "--set", "url=https://code.example/pr/42",
                "--set", "short=Sign-in now locks after five tries (PR 42)", "--set", "task=login-fix/v1/T2")
    assert "warning" not in out
    assert ledger.events(p.root, kind="done")[0]["evidence"]["task"] == "login-fix/v1/T2"


def test_a_task_that_is_not_a_task_id_is_refused(ns_root, fake_adapter):
    p = Project(ns_root)
    with pytest.raises(UsageError, match="task id"):
        p.run("dev-lead", "done", merge_intent(p), "--set", "short=x (PR 42)", "--set", "task=login fix")


def test_an_effect_that_is_not_a_merge_never_warns(ns_root):
    p = Project(ns_root)
    p.set_factory({"actions": {"publish_post": "auto"}})
    i = p.run("dev-lead", "intent", "publish_post", "--factory", "dev", "--key", "post=launch-1",
              "--content-hash", HASH_A, "--auto", p.policy_hash)["intent"]
    assert "warning" not in p.run("dev-lead", "done", i, "--set", "url=https://social.example/p/1")


# --------------------------------------------------------------------------
# plans-store: older plan versions, flags grouped per plan (scope item 7)
# --------------------------------------------------------------------------

def store_task(root, tid, stage="ready", closed=None):
    rid = tid
    path = root / "factories" / "dev" / "tasks" / f"{records.task_file_name(rid)}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = {"skill": "0.2.0", "written_at": NOW, "id": tid, "role": "dev-lead", "title": f"Task {tid}",
              "plan_task": tid, "stage": stage, "stage_since": NOW, "blocked": False, "owner": "dev-lead",
              "links": [], "updated_by": "dev-lead", "lead_number": 1, "factory": "dev"}
    if closed:
        fields["closed_reason"] = closed
    path.write_text(records.join_front_matter(fields, ""))


def lead_status(root, plans):
    (root / "factories" / "dev").mkdir(parents=True, exist_ok=True)
    (root / "factories" / "dev" / "status.json").write_text(json.dumps(
        {"written_at": NOW, "state": "running", "plans": plans, "tasks": []}))


def plans_store(root):
    return steward.run_checks(ctx(root), ["plans-store"])[1]


def test_a_closed_task_of_an_older_listed_plan_version_is_explained(ns_root, monkeypatch):
    root = setup(ns_root, monkeypatch, scope=["**"])
    lead_status(root, [{"slug": "login", "version": 3, "status": "running"}])  # only the version it runs
    for v in (1, 2):
        for t in (1, 2, 3):
            store_task(root, f"login/v{v}/T{t}", stage="done", closed=f"carried to v{v + 1}")
    store_task(root, "login/v3/T1")
    assert plans_store(root) == []


def test_an_open_task_of_an_older_version_is_still_a_flag_grouped_per_plan(ns_root, monkeypatch):
    root = setup(ns_root, monkeypatch, scope=["**"])
    lead_status(root, [{"slug": "login", "version": 2, "status": "running"}])
    store_task(root, "login/v1/T1", stage="done", closed="carried to v2")
    store_task(root, "login/v1/T2")
    store_task(root, "login/v1/T3", stage="build")
    for t in (1, 2):
        store_task(root, f"side/v1/T{t}")
    store_task(root, "lone/v1/T1")
    flags = plans_store(root)
    assert [f["what"] for f in flags] == [
        "2 tasks of login/v1 in dev's task store have no plan or intake item behind them: T2, T3",
        "task lone/v1/T1 in dev's task store has no plan or intake item behind it",  # one: as before
        "2 tasks of side/v1 in dev's task store have no plan or intake item behind them: T1, T2",
    ]
    assert flags[0]["evidence"].endswith("names login/v1; v2 is listed, but these are still open")
    assert "is listed" not in flags[2]["evidence"]


def test_a_newer_version_does_not_explain_another_plans_task(ns_root, monkeypatch):
    root = setup(ns_root, monkeypatch, scope=["**"])
    lead_status(root, [{"slug": "login", "version": 4, "status": "running"}])
    store_task(root, "login-old/v1/T1", stage="done", closed="carried")
    assert [f["what"] for f in plans_store(root)] == [
        "task login-old/v1/T1 in dev's task store has no plan or intake item behind it"]
