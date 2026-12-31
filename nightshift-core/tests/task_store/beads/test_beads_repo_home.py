"""beads T3, check 9: the repo home, against a local bare remote only (no real repo, no network).

With ``home: <repo>`` every write is T2's and then pushes the database to ``refs/dolt/data`` in that repo, as the
same last step as the saved generation; ``bootstrap`` in a fresh copy reads the tasks back, checked against the
newest good generation. A repo that is public, not marked private, or not in ``repos`` is refused before any
write and any push. A push the repo refuses is reported and never forced. Test 5, a real private repo, is the
check left (T5's CHANGELOG names it). Everything here is made up.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from nslib import Refused, records

CORE = Path(__file__).resolve().parents[3]
T1, T2 = "acme-plan/v1/T1", "acme-plan/v1/T2"
REPO = "acme-app"


def _load():
    name = "ns_task_store_beads_repo_home"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, CORE / "adapters" / "task_store" / "beads" / "repo_home.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


R = _load()


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def bare(tmp_path):
    """A local bare repo with one commit on main, standing in for the project's private repo."""
    b = tmp_path / "acme-app.git"
    git("init", "-q", "--bare", str(b))
    seed = tmp_path / "seed"
    git("init", "-q", str(seed))
    git("-c", "user.name=Example Owner", "-c", "user.email=1+example-owner@users.noreply.github.com",
        "commit", "-q", "--allow-empty", "-m", "init", cwd=seed)
    git("push", "-q", str(b), "HEAD:main", cwd=seed)
    return b


def refs(bare) -> dict:
    out = git("--git-dir", str(bare), "for-each-ref", "--format=%(refname) %(objectname)")
    return dict(line.split(" ", 1) for line in out.splitlines())


def home(disk, bx, visibility="private", in_repos=True, settings=True):
    text = ("commit_author:\n  name: Example Owner\n  email: " + bx.NOREPLY + "\n"
            + (f"repos: [{REPO}]\n" if in_repos else "repos: [acme-other]\n")
            + (f"repo_settings:\n  {REPO}:\n    address: acme/acme-app\n    visibility: {visibility}\n" if settings else "")
            + f"services:\n  task_store:\n    adapter: beads\n    home: {REPO}\n    confirm: wait_15s\n")
    (disk.root / "nightshift.yaml").write_text(text)


def store(disk, bare, container="c1", role=None, **kw):
    ctx = records.make_ctx(disk.root, role=role or "dev-lead")
    return R.RepoHomeStore(ctx, "acme-dev", remote=str(bare), local=disk.tmp / "local" / container,
                           folder=disk.folder(container), clock=disk.clock,
                           waits={"confirm": 120, "wait_15s": 15, "poll": 1.0}, **kw)


def test_each_write_pushes_and_a_fresh_copy_bootstraps_the_tasks_back(disk, bx, bare):
    home(disk, bx)
    lead = store(disk, bare)
    assert R.home_of(disk.root) == REPO and lead.remote == str(bare)
    seen = []
    a = lead.create({"id": T1, "title": "Build the first part", "labels": ["api"]}, 1)
    seen.append(refs(bare)["refs/dolt/data"])
    a = lead.update(T1, 1, a["version"], stage="build", comment="started")
    seen.append(refs(bare)["refs/dolt/data"])
    b = lead.create({"id": T2, "title": "Build the second part"}, 1)
    b = lead.close(T2, 1, b["version"], "done")
    seen.append(refs(bare)["refs/dolt/data"])
    assert a["pushed"] is True and b["pushed"] is True
    assert len(set(seen)) == 3                                 # a push after each write
    assert "refs/heads/__dolt_remote_info__" in refs(bare)     # why a public repo is refused
    assert lead.fs.list("gen")                                 # T2's generations are saved too

    fresh = lead.bootstrap(disk.tmp / "local" / "fresh")       # a fresh copy, from the repo alone
    assert fresh["tasks"] == lead.db_tasks()
    assert {t: v["stage"] for t, v in fresh["tasks"].items()} == {T1: "build", T2: "done"}
    assert fresh["tasks"][T1]["comments"][0]["text"] == "started" and fresh["tasks"][T2]["closed_reason"] == "done"
    assert fresh["generation"] == b["generation"]
    copy = disk.tmp / "local" / "fresh"
    assert [p for p in copy.rglob("*") if p.name in ("AGENTS.md", "CLAUDE.md")] == []
    assert not str(copy.resolve()).startswith(str(disk.root.resolve()))


def test_a_restored_lead_pushes_on_from_the_same_history(disk, bx, bare):
    home(disk, bx)
    lead = store(disk, bare)
    a = lead.create({"id": T1, "title": "Build the first part"}, 1)
    disk.set_lead(2)
    new = store(disk, bare, container="c2")
    new.start(2)                                               # a new container restores, then saves and pushes
    w = new.update(T1, 2, new.get(T1)["task"]["version"], stage="review")
    assert w["pushed"] is True
    fresh = new.bootstrap(disk.tmp / "local" / "fresh")
    assert fresh["tasks"][T1]["stage"] == "review"


@pytest.mark.parametrize("case", ["public", "not private", "not in repos"])
def test_a_public_repo_or_one_not_in_repos_is_refused_before_any_push(disk, bx, bare, case):
    if case == "public":
        home(disk, bx, visibility="public")
    elif case == "not private":
        home(disk, bx, settings=False)
    else:
        home(disk, bx, in_repos=False)
    before = refs(bare)
    with pytest.raises(Refused, match="nothing pushed"):
        store(disk, bare).create({"id": T1, "title": "Build the first part"}, 1)
    assert refs(bare) == before and "refs/dolt/data" not in before
    assert disk.files() == {}                                  # no write either
    assert not (disk.tmp / "local" / "c1").exists()


def test_a_push_the_repo_refuses_is_reported_and_never_forced(disk, bx, bare):
    home(disk, bx)
    other = store(disk, bare, container="elsewhere")           # made up: another database pushed first
    other._fresh_db()
    other.run_bd("create", "--title", "not this store's", "--json")
    assert other.push()["pushed"] is True
    theirs = refs(bare)["refs/dolt/data"]
    disk.base.mkdir(parents=True, exist_ok=True)
    out = store(disk, bare).create({"id": T1, "title": "Build the first part"}, 1)
    assert out["pushed"] is False and out["push_error"]
    assert refs(bare)["refs/dolt/data"] == theirs              # never replaced
    assert out["generation"] in disk.folder("x").list("gen")   # the generation is saved either way


def test_the_home_picks_the_store(disk, bx, bare):
    ctx = records.make_ctx(disk.root, role="dev-lead")
    assert type(R.store_for(ctx, "acme-dev", local=disk.tmp / "l1")) is R.A.BeadsStore
    home(disk, bx)
    assert type(R.store_for(ctx, "acme-dev", local=disk.tmp / "l2", remote=str(bare))) is R.RepoHomeStore
    assert R.remote_url({"address": str(bare)}) == str(bare)


def test_a_repo_home_with_only_the_code_hosts_own_address_is_refused_not_guessed(disk, bx, bare):
    home(disk, bx)                                             # address: acme/acme-app
    ctx = records.make_ctx(disk.root, role="dev-lead")
    with pytest.raises(Refused, match="code host's own form"):
        R.RepoHomeStore(ctx, "acme-dev", local=disk.tmp / "local" / "c1", folder=disk.folder("c1"))
    assert disk.files() == {} and not (disk.tmp / "local" / "c1").exists()
    source = (CORE / "adapters" / "task_store" / "beads" / "repo_home.py").read_text()
    assert "github.com" not in source.lower()                  # no code host's address in the store
