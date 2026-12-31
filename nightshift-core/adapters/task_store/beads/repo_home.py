"""The repo home for the Beads task store (docs/adapters.md, "Home in a repo"; design.md, the repo home, check 9).

With ``services.task_store.home: <repo>`` the store is T2's (adapter.py) in every step: the journal, generations in
``factories/<name>/task-store/``, restore, confirm and reads stay as they are. The repo home only adds where a copy
goes: after each saved generation, as the same last step, the database is pushed to ``refs/dolt/data`` in that
repo (``bd dolt push``), and a fresh copy can read it back with ``bd bootstrap`` (``bootstrap``), checked against
the newest good generation.

A repo home publishes the tasks to anyone who can read the repo: the push writes ``refs/dolt/data`` and creates a
git branch, ``__dolt_remote_info__``, in the repo. So a repo that is public in ``repo_settings``, or not in
``repos``, is refused when the store is made, before any write and any push.

A push never replaces what the repo holds: a push the repo refuses (another writer pushed history this copy
lacks) is reported, ``pushed: false``, never forced. The generation in project files is saved either way.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

from nslib import CheckFailed, Refused, UsageError, records

HERE = Path(__file__).resolve().parent
REF = "refs/dolt/data"
REMOTE = "origin"


def _load_adapter():
    name = "ns_task_store_beads_adapter"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, HERE / "adapter.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


A = _load_adapter()
snap = A.snap


def home_of(root) -> str:
    ts = (A._nightshift_yaml(root).get("services") or {}).get("task_store")
    return (ts.get("home") if isinstance(ts, dict) else None) or "project_files"


def check_home(root, repo: str) -> dict:
    """The repo's settings, or Refused: a repo home must be a repo in ``repos`` that isn't public."""
    ns = A._nightshift_yaml(root)
    if repo in (None, "", "project_files"):
        raise UsageError("a repo home names a repo in repos; project_files is the default home")
    if repo not in (ns.get("repos") or []):
        raise Refused(f"task store home {repo!r} is not a repo in repos: nothing pushed")
    settings = (ns.get("repo_settings") or {}).get(repo)
    if not isinstance(settings, dict) or settings.get("visibility") != "private":
        why = "public" if isinstance(settings, dict) and settings.get("visibility") == "public" else "not marked private"
        raise Refused(f"task store home {repo!r} is {why} in repo_settings: a push writes {REF} and a "
                      "__dolt_remote_info__ branch, which would publish the tasks; nothing pushed")
    return settings


def remote_url(settings: dict) -> str:
    """The git address to push to, when ``repo_settings`` gives one (a git URL or a path). The store never builds
    one from a code host's own form (owner/name): which host that is, and its address, is the code host's to
    say, so such a repo home is refused with nothing written rather than pushed to a guessed place."""
    address = str(settings.get("address") or "")
    if "://" in address or address.startswith(("/", "git@")):
        return address
    raise Refused(f"task store home: repo address {address!r} is in the code host's own form, not a git address "
                  "the store can push to; nothing pushed. Give the repo's git address, until the code host "
                  "can turn its address into one")


class RepoHomeStore(A.BeadsStore):
    """T2's store, plus a push to the repo after every saved generation. ``remote`` overrides the address
    (tests use a local bare repo)."""

    def __init__(self, ctx, factory: str, repo: str | None = None, remote: str | None = None, **kw):
        repo = repo or home_of(ctx.root)
        settings = check_home(ctx.root, repo)                 # refused here: before any write and any push
        super().__init__(ctx, factory, **kw)
        self.repo = repo
        self.remote = remote or remote_url(settings)
        self.pushes: list[dict] = []

    def _ensure_remote(self):
        listed = self.run_bd("dolt", "remote", "list", check=False)
        if REMOTE not in listed.split():
            self.run_bd("dolt", "remote", "add", REMOTE, self.remote)

    def push(self) -> dict:
        """Push the database to ``refs/dolt/data``. A refused push is reported, never forced."""
        self._ensure_remote()
        p = subprocess.run([self.bd, "dolt", "push"], cwd=str(self.db), env=self._env(), capture_output=True,
                           text=True, timeout=300)
        out = {"pushed": p.returncode == 0, "head": self.head(), "repo": self.repo}
        if p.returncode != 0:
            out["error"] = (p.stderr or p.stdout).strip()[-400:]
        self.pushes.append(out)
        return out

    def _save(self, st, gen, covers, replayed):
        m = super()._save(st, gen, covers, replayed)
        self.push()                                             # the same last step as the saved generation
        return m

    def _write(self, *a, **kw):
        out = super()._write(*a, **kw)
        if self.pushes:
            last = self.pushes[-1]
            out["pushed"] = last["pushed"]
            if not last["pushed"]:
                out["push_error"] = last.get("error")
        return out

    def bootstrap(self, local) -> dict:
        """Read the store back from the repo into a fresh copy (``bd bootstrap``) in ``local``, outside every repo,
        and check it against the newest good generation's tasks.jsonl. Returns the tasks and the generation."""
        local = Path(local)
        for d in ("db", "home"):
            shutil.rmtree(local / d, ignore_errors=True)
        (local / "db").mkdir(parents=True)
        (local / "home").mkdir()
        copy = A.BeadsStore(self.ctx, self.factory, local=local, folder=self.fs, confirm=self.confirm_mode,
                            clock=self.clock, bd=self.bd)
        copy._git("init", "-q")
        copy._git("remote", "add", REMOTE, self.remote)
        name, email = A.commit_author(self.root)
        copy._git("config", "user.email", email)
        copy._git("config", "user.name", name)
        copy.run_bd("bootstrap", "--non-interactive")
        copy.run_bd("metrics", "off")
        tasks = copy.db_tasks()
        view = copy.view()
        if view["generation"] is None:
            raise CheckFailed("no good generation to check the repo's copy against")
        if tasks != view["tasks"]:
            raise CheckFailed(f"the repo's copy differs from generation {view['generation']}'s tasks.jsonl")
        return {"tasks": tasks, "generation": view["generation"], "head": copy.head(), "store": copy}


def store_for(ctx, factory: str, **kw):
    """The store for this project's home: T2's for project_files, this one for a repo."""
    if home_of(ctx.root) == "project_files":
        return A.BeadsStore(ctx, factory, **kw)
    return RepoHomeStore(ctx, factory, **kw)
