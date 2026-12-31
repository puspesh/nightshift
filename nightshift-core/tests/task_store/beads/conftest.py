"""Fixtures for the Beads task store tests (beads v1, checks 2 to 8), against the real pinned ``bd``.

``bd`` must be on PATH: without it every test here fails (never skips), since the owner's rule (no data loss, no
overwrite, no dirty reads) is tested against the real database, not a mock. To get it for a local run:
``npm install --no-save @beads/bd@1.5.1`` in a scratch folder, then put its ``node_modules/.bin`` on PATH.

``world`` is the shared folder the stores write to: ``disk`` (a real folder, snapshot.Folder) or ``double``
(folder_double.SharedFolder, where another container's files arrive up to 10 seconds late). Tests of checks 3 to
6 take ``world`` and so run on both (check 7). Every store in a world shares one simulated clock, so a wait costs
no real time; each container has its own local disk under the test's tmp folder. Everything here is made up.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

CORE = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from nslib import hashing, records  # noqa: E402
from folder_double import SharedFolder, SimClock  # noqa: E402

FACTORY = "acme-dev"
LEAD = "dev-lead"
NOW = "2026-12-31T08:00:00Z"
NOREPLY = "1+example-owner@users.noreply.github.com"


def _load_adapter():
    name = "ns_task_store_beads_adapter"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, CORE / "adapters" / "task_store" / "beads" / "adapter.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


A = _load_adapter()
snap = A.snap


class Crash(BaseException):
    """The lead dies here: nothing after this point runs (BaseException, so no handler in the store catches it)."""


def crash_at(point):
    def fn(store):
        raise Crash(point)
    return {point: fn}


@pytest.fixture(autouse=True, scope="session")
def bd_pinned():
    """Fail, never skip, when the pinned bd isn't on PATH."""
    if shutil.which("bd") is None:
        pytest.fail(f"bd {A.BD_VERSION} must be on PATH for the task store tests: npm install --no-save "
                    f"@beads/bd@{A.BD_VERSION} and put node_modules/.bin on PATH", pytrace=False)


@pytest.fixture(scope="session")
def init_template(tmp_path_factory):
    """One database made by the real ``bd init`` steps (BeadsStore._fresh_db), for the copies below."""
    base = tmp_path_factory.mktemp("bd-template")
    root = base / "nightshift"
    root.mkdir()
    (root / "nightshift.yaml").write_text("commit_author:\n  name: Example Owner\n  email: " + NOREPLY + "\n")
    store = A.BeadsStore(records.make_ctx(root, role=LEAD), FACTORY, local=base / "local", folder=snap.Folder(base / "x"))
    store.local.mkdir(parents=True)
    _REAL_FRESH_DB(store)
    return store.local


_REAL_FRESH_DB = A.BeadsStore._fresh_db


@pytest.fixture(autouse=True)
def fast_init(request, monkeypatch):
    """``bd init`` takes about 3 seconds and a restore runs it each time, so most tests copy one database the real
    steps made (same bd, same flags, same git email) instead of running them again. Tests that take ``real_init``
    run the real steps: the setup test and the fresh-copy restore of check 2."""
    if "real_init" in request.fixturenames:
        return
    template = request.getfixturevalue("init_template")

    def copy(store):
        for d in ("db", "home", "backup", "restore"):
            shutil.rmtree(store.local / d, ignore_errors=True)
        store.local.mkdir(parents=True, exist_ok=True)
        shutil.copytree(template / "db", store.db, symlinks=True)
        shutil.copytree(template / "home", store.local / "home", symlinks=True)

    monkeypatch.setattr(A.BeadsStore, "_fresh_db", copy)


@pytest.fixture
def real_init():
    """Run the real ``bd init`` steps in this test (see fast_init)."""
    return True


class World:
    def __init__(self, kind: str, root: Path, tmp: Path):
        self.kind, self.root, self.tmp = kind, root, tmp
        self.clock = SimClock()
        self.base = root / "factories" / FACTORY / "task-store"
        self.shared = SharedFolder(self.clock) if kind == "double" else None

    # ---- the project ------------------------------------------------------

    def set_lead(self, number: int, role: str = LEAD):
        agents = [
            {"role": role, "kind": "lead", "factory": FACTORY, "lead_number": number, "state": "running",
             "thread": "cmsg_01Example", "model": "opus", "standing": True, "last_seen": NOW},
            {"role": "orchestrator", "kind": "orchestrator", "state": "running", "last_seen": NOW},
            {"role": "steward", "kind": "steward", "state": "running", "last_seen": NOW},
        ]
        d = self.root / "status"
        d.mkdir(parents=True, exist_ok=True)
        (d / "agents.json").write_text(json.dumps({"skill": "0.2.0", "written_at": NOW, "agents": agents}))

    # ---- stores -----------------------------------------------------------

    def folder(self, container: str):
        return self.shared.view(container) if self.shared else snap.Folder(self.base)

    def store(self, role: str = LEAD, container: str = "c1", confirm: str = "wait_15s", hooks=None, **waits):
        ctx = records.make_ctx(self.root, role=role)
        w = {"confirm": 120, "wait_15s": 15, "poll": 1.0, **waits}
        return A.BeadsStore(ctx, FACTORY, local=self.tmp / "local" / container, folder=self.folder(container),
                            confirm=confirm, waits=w, hooks=hooks, clock=self.clock)

    def settle(self):
        """Let every closed file reach every container (longer than the slowest arrival)."""
        self.clock.advance(11)

    # ---- what is in task-store/ -------------------------------------------

    def files(self) -> dict:
        """{name: (size, sha256)} of every file in task-store/, as anyone could list it."""
        if self.shared:
            return {rel: (len(d), hashing.digest(d)) for rel, d in self.shared.names().items()}
        if not self.base.exists():
            return {}
        return {str(p.relative_to(self.base)): (p.stat().st_size, hashing.digest(p.read_bytes()))
                for p in sorted(self.base.rglob("*")) if p.is_file()}

    def put(self, rel: str, data: bytes, container: str = "tamper"):
        """A test writes a file into task-store/ directly (a broken or late copy), once, like any writer."""
        self.folder(container).create(rel, data)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "nightshift"
    root.mkdir()
    (root / "nightshift.yaml").write_text(
        "commit_author:\n  name: Example Owner\n  email: " + NOREPLY + "\n"
        "services:\n  task_store:\n    adapter: beads\n    home: project_files\n    confirm: second_session\n")
    return root


@pytest.fixture
def disk(project, tmp_path):
    w = World("disk", project, tmp_path)
    w.set_lead(1)
    return w


@pytest.fixture(params=["disk", "double"])
def world(request, project, tmp_path):
    w = World(request.param, project, tmp_path)
    w.set_lead(1)
    return w


@pytest.fixture
def bx():
    """The adapter, its snapshot module and the helpers above, for the test files."""
    return SimpleNamespace(A=A, snap=snap, Crash=Crash, crash_at=crash_at, FACTORY=FACTORY, LEAD=LEAD,
                           NOREPLY=NOREPLY)
