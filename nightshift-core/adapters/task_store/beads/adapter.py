"""Beads: a task store with a local database (docs/adapters.md, "A store with a local database", "The `beads` adapter").

Each factory's store is a Beads database (``bd``, pinned to BD_VERSION, the version adapter.yaml names) on the
lead's own container disk. Its home is ``factories/<factory>/task-store/`` in project files, which holds three
kinds of file, each written once under a name no other writer uses (snapshot.py):

- ``journal/<name>.json``: one per write, written, closed and read back before the database is written;
- ``gen/<name>/``: a generation: ``backup.tgz`` (a packed ``bd backup sync``), ``tasks.jsonl`` (``bd export``, the
  read view) and, written last, ``manifest.json``;
- ``confirm/<generation>-<role>.json``: the orchestrator's or the steward's read-back of a generation.

A task is the files adapter's task record (id, title, stage, blocked, labels, waits_on, closed_reason, history and
the plan's fields), kept whole in the Beads issue's metadata under ``ns`` next to its ``version``: the journal
entry of its last change, ``{generation: <entry name>, seq}``. Beads' own status, labels, dependencies, comments
and close reason mirror it, so a restored database holds them natively too. A write names the ``base`` it read;
a task no longer at its base is refused, "changed since you read it". The plan's task id becomes the issue id
(``t-`` and the id with ``/`` as ``-``), chosen before the write, so a replay makes the same id.

The steps of a write and of a restore are docs/adapters.md's, numbered the same in ``_write`` and ``start``.
A batch (``batch``: ``tasks from-plan``, migrate, an end) journals each
write the same way and saves and waits once, at its end. The commands built on the operations are in from_plan.py
and other_writers.py. Named points (``HOOK_POINTS``) let the crash tests stop the lead at each step.

Only the standard library; ``bd`` is run as a command with a clean environment.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from nslib import CheckFailed, NotEnabled, NotFound, Refused, UsageError
from nslib import hashing, records

HERE = Path(__file__).resolve().parent
BD_VERSION = "1.5.1"
PREFIX = "t"
CONFIRM_WAIT_S = 120  # second_session: wait up to 2 minutes for a confirm file
WAIT_15S = 15         # wait_15s
ARRIVAL_S = 15        # a start lists, waits this long for files on their way, and lists again
ARRIVAL_TRIES = 4
POLL_S = 1.0
CONFIRMS = ("second_session", "wait_15s")
CONFIRMERS = ("orchestrator", "steward")
STAGES = ("ready", "build", "review", "waiting", "done")
STATUS = {"ready": "open", "build": "in_progress", "review": "in_progress", "waiting": "in_progress",
          "done": "closed"}
TASK_ID = records.TASK_ID_RE
LABEL = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# Fields a create or --set may not give: what the store keeps itself, and what has its own operation.
OWN = {"id", "factory", "stage_since", "blocked", "blocked_on", "history", "updated_by", "lead_number",
       "closed_reason", "labels", "waits_on", "comments", "version"}
FROZEN = {"plan_task", "done_when", "touches", "checks", "plan", "plan_version", "carried_from", "decision", "stage"}
BACKUP, VIEW = "backup.tgz", "tasks.jsonl"
# What a create may carry over from an earlier task (a carried plan row, a migrated task file), from a command built
# on the operations only: ``tasks create`` still refuses them.
PRIOR = {"waits_on", "blocked", "blocked_on", "history", "stage_since"}
# This store's commands beyond the manifest's operations; the core routes them here (docs/cli.md, "tasks").
ON_TOP = ("start", "confirm", "conflicts", "health", "from-plan", "migrate")
HOOK_POINTS = (
    "start_window", "before_journal", "journal_part", "after_journal", "after_lead_check", "after_db",
    "gen_part:backup.tgz", "gen_part:tasks.jsonl", "before_manifest", "manifest_part", "after_manifest",
    "during_wait",
)


def _load_beside(stem: str):
    """A module beside this file, under a name no other adapter's module can take."""
    name = f"ns_task_store_beads_{stem}"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, HERE / f"{stem}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


snap = _load_beside("snapshot")


def bd_id(task_id: str) -> str:
    return f"{PREFIX}-" + check_task_id(task_id).replace("/", "-")


def check_task_id(task_id) -> str:
    if not isinstance(task_id, str) or not TASK_ID.match(task_id):
        raise UsageError(f"not a task id (<slug>/v<N>/T<n>): {task_id!r}")
    return task_id


def check_base(base):
    if base is None:
        return None
    if not isinstance(base, dict) or snap.parse(base.get("generation") or "") is None \
            or not isinstance(base.get("seq"), int) or base["seq"] < 1:
        raise UsageError(f"base is {{generation, seq}} of the task's last change, as get returns it: {base!r}")
    return {"generation": base["generation"], "seq": base["seq"]}


class RealClock:
    def now(self) -> float:
        return time.monotonic()

    def sleep(self, s: float) -> None:
        time.sleep(s)


# --------------------------------------------------------------------------
# Applying one operation to a task record: pure, so a replay gives the same result
# --------------------------------------------------------------------------

def apply(task: dict | None, entry: dict) -> dict:
    """The task after ``entry``, or Refused / UsageError. Same input, same output: replay depends on it."""
    op, f, at = entry["operation"], dict(entry["fields"] or {}), entry["at"]
    version = {"generation": entry["entry"], "seq": entry["seq"]}
    if op == "create":
        if task is not None:
            raise Refused(f"task {entry['task']} already exists (its fixed id); a create is never done twice")
        if entry["base"] is not None:
            raise UsageError("a create has no base")
        bad = sorted(k for k in f if k in OWN - PRIOR - {"labels", "closed_reason", "factory"})
        if bad:
            raise UsageError(f"create sets these itself: {', '.join(bad)}")
        if not f.get("title"):
            raise UsageError("a task needs a title")
        stage = f.setdefault("stage", "ready")
        if stage not in STAGES:
            raise UsageError(f"stage must be one of {', '.join(STAGES)}")
        if "closed_reason" in f and stage != "done":
            raise UsageError("closed_reason goes only on a task created done (a carried done task)")
        for name in f.get("labels") or []:
            _check_label(name)
        new = {**f, "id": entry["task"], "stage_since": f.get("stage_since") or at, "blocked": bool(f.get("blocked")),
               "waits_on": list(f.get("waits_on") or []), "labels": list(f.get("labels") or []), "comments": []}
        new.setdefault("plan_task", entry["task"])
        new.setdefault("depends", [])
        origin = f.get("carried_from") or f.get("copied_from")
        return _stamp(new, entry, version, f"created from {origin}" if origin else "created")
    if task is None:
        raise NotFound(f"no task {entry['task']}")
    if task.get("version") != entry["base"]:
        raise Refused(f"task {entry['task']} changed since you read it (its version is {task.get('version')}, "
                      f"you read {entry['base']}): read it again")
    if task.get("stage") == "done":
        raise Refused(f"task {entry['task']} is done; done tasks are never changed")
    new = json.loads(json.dumps(task))
    changes = []
    if op == "update":
        stage = f.get("stage")
        if stage is not None:
            if stage == "done":
                raise UsageError("use close to finish a task")
            if stage not in STAGES:
                raise UsageError(f"stage must be one of {', '.join(STAGES)}")
            if stage != new["stage"]:
                new["stage"], new["stage_since"] = stage, at
                changes.append(f"stage {stage}")
        if f.get("blocked") is not None and f.get("unblock"):
            raise UsageError("give blocked or unblock, not both")
        if f.get("blocked") is not None:
            new["blocked"] = True
            if f["blocked"] not in new["waits_on"]:
                new["waits_on"].append(f["blocked"])
                new.setdefault("blocked_on", []).append(f["blocked"])
            changes.append(f"blocked on {f['blocked']}")
        if f.get("unblock"):
            on = set(new.pop("blocked_on", []) or [])
            new["waits_on"] = [w for w in new["waits_on"] if w not in on]
            new["blocked"] = False
            changes.append("unblocked")
        for key, value in (f.get("sets") or {}).items():
            if key in OWN or key in FROZEN:
                raise UsageError(f"set can't change {key}; use its own operation, or a new plan version for frozen fields")
            new[key] = value
            changes.append(f"set {key}")
        if f.get("comment"):
            new["comments"].append({"at": at, "actor": entry["actor"], "text": str(f["comment"])})
            changes.append("comment")
        if not changes:
            raise UsageError("update needs a stage, blocked, unblock, a set or a comment")
    elif op == "close":
        reason = f.get("reason") or "done"
        new["stage"], new["stage_since"], new["closed_reason"] = "done", at, reason
        changes.append(f"closed: {reason}")
    elif op == "label":
        add, remove = f.get("add"), f.get("remove")
        if bool(add) == bool(remove):
            raise UsageError("give add LABEL or remove LABEL")
        name = _check_label(add or remove)
        if name == new.get("factory"):
            raise Refused(f"{name!r} is a factory's label; it decides who writes the task and never changes")
        if add and name not in new["labels"]:
            new["labels"].append(name)
        if remove and name in new["labels"]:
            new["labels"].remove(name)
        changes.append(f"label {'+' if add else '-'}{name}")
    elif op == "link":
        other = f.get("waits_on")
        target = (other or "").rpartition(":")[2]
        check_task_id(target)
        if target == entry["task"]:
            raise UsageError("a task can't wait on itself")
        if other not in new["waits_on"]:
            new["waits_on"].append(other)
        changes.append(f"link waits-on {other}")
    else:
        raise UsageError(f"not an operation: {op}")
    return _stamp(new, entry, version, "; ".join(changes))


def _check_label(name) -> str:
    if not isinstance(name, str) or not LABEL.match(name):
        raise UsageError(f"bad label {name!r}: lowercase letters, digits and hyphens")
    return name


def _stamp(task: dict, entry: dict, version: dict, change: str) -> dict:
    task["lead_number"] = entry["lead_number"]
    task["updated_by"] = entry["actor"]
    task["version"] = version
    task["history"] = list(task.get("history") or []) + [
        {"at": entry["at"], "actor": entry["actor"], "lead_number": entry["lead_number"], "change": change,
         "entry": entry["entry"]}]
    return task


def tasks_from_view(data: bytes) -> dict:
    """{task id: task} from a ``tasks.jsonl`` (``bd export``): the record kept in each issue's metadata."""
    out = {}
    for line in data.decode("utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        task = ((row.get("metadata") or {}).get("ns"))
        if row.get("_type", "issue") == "issue" and isinstance(task, dict) and task.get("id"):
            out[task["id"]] = task
    return out


# --------------------------------------------------------------------------
# The store
# --------------------------------------------------------------------------

class BeadsStore:
    """One factory's store. ``folder`` is the shared task-store/ folder (snapshot.Folder, or the tests' double);
    ``local`` is this container's own disk."""

    def __init__(self, ctx, factory: str, local=None, folder=None, confirm: str | None = None,
                 waits: dict | None = None, hooks: dict | None = None, clock=None, bd: str = "bd"):
        self.ctx = ctx
        self.root = Path(ctx.root)
        self.factory = records.check_name(factory, "factory")
        self.fs = folder if folder is not None else snap.Folder(self.root / "factories" / factory / "task-store")
        self.local = Path(local) if local is not None else default_local(self.root, factory, ctx.role)
        self.confirm_mode = confirm or configured_confirm(self.root)
        if self.confirm_mode not in CONFIRMS:
            raise UsageError(f"confirm must be one of {', '.join(CONFIRMS)}")
        w = waits or {}
        self.confirm_wait = float(w.get("confirm", CONFIRM_WAIT_S))
        self.wait_15s = float(w.get("wait_15s", WAIT_15S))
        self.poll = float(w.get("poll", POLL_S))
        self.arrival = float(w.get("arrival", ARRIVAL_S))
        self.hooks = hooks or {}
        self.clock = clock or RealClock()
        self.bd = bd
        self._batch = None  # the open batch, or None

    # ---- small helpers ----------------------------------------------------

    def _hook(self, point: str):
        fn = self.hooks.get(point)
        if fn:
            fn(self)

    def now_iso(self) -> str:
        return records.now_iso(self.ctx)

    @property
    def db(self) -> Path:
        return self.local / "db"

    def _env(self) -> dict:
        # A clean environment: no session ids or tool settings leak into the database (bd export would keep them).
        return {"PATH": os.environ.get("PATH", ""), "HOME": str(self.local / "home"), "BD_NON_INTERACTIVE": "1",
                "LANG": "C.UTF-8"}

    def run_bd(self, *args, cwd=None, check=True) -> str:
        if shutil.which(self.bd, path=os.environ.get("PATH")) is None:
            raise CheckFailed(f"bd {BD_VERSION} isn't installed: add it to the environment's setup script "
                              "(adapters/task_store/beads/adapter.yaml, setup)")
        p = subprocess.run([self.bd, *args], cwd=str(cwd or self.db), env=self._env(), capture_output=True,
                           text=True, timeout=120)
        if check and p.returncode != 0:
            raise CheckFailed(f"bd {' '.join(args[:2])} failed: {(p.stderr or p.stdout).strip()[:400]}")
        return p.stdout

    def _git(self, *args):
        subprocess.run(["git", *args], cwd=str(self.db), env=self._env(), check=True, capture_output=True)

    def check_version(self) -> str:
        out = self.run_bd("version", cwd=self.local)
        if f"bd version {BD_VERSION} " not in out + " ":
            raise CheckFailed(f"bd must be the pinned {BD_VERSION}; found {out.strip()[:80]!r}")
        return out.strip()

    # ---- local state ------------------------------------------------------

    @contextmanager
    def lock(self):
        """Step 1: the local write lock, a lock file on this container's own disk."""
        self.local.mkdir(parents=True, exist_ok=True)
        with open(self.local / "lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    def state(self) -> dict | None:
        try:
            return json.loads((self.local / "state.json").read_text())
        except (FileNotFoundError, ValueError):
            return None

    def _save_state(self, st: dict):
        tmp = self.local / "state.json.tmp"
        tmp.write_text(json.dumps(st))
        os.replace(tmp, self.local / "state.json")  # the container's own disk, not the shared folder

    def _marker(self, on: bool):
        m = self.local / "writing"
        if on:
            m.write_text(self.now_iso())
        elif m.exists():
            m.unlink()

    # ---- who may write ----------------------------------------------------

    def _lead_entry(self) -> dict:
        leads = [a for a in records.load_agents(self.root) if a.get("kind") == "lead" and a.get("factory") == self.factory]
        if not leads:
            raise Refused(f"{self.factory} has no lead in status/agents.json")
        if len(leads) > 1:
            raise Refused(f"{self.factory} has {len(leads)} leads; a store with a local database has one writer")
        return leads[0]

    def writer(self, lead_number) -> dict:
        """Steps 2 and 5: the caller holds the factory's current lead number in agents.json. The orchestrator
        writes under the lead's number only once it has raised it (``agents raise-lead``), checked in ``_ready``."""
        role = records.need_role(self.ctx)
        if lead_number is None:
            raise UsageError("task store writes need --lead-number N")
        lead = self._lead_entry()
        held = lead.get("lead_number")
        if role != "orchestrator" and role != lead.get("role"):
            raise Refused(f"{role} is not the lead of {self.factory}; only its lead writes its tasks")
        if held is None or int(held) != int(lead_number):
            raise Refused(f"stale lead number: {role} gave {lead_number}, status/agents.json has {held}")
        return lead

    # ---- the database -----------------------------------------------------

    def _fresh_db(self):
        """A new, empty database: ``bd init --stealth`` outside every repo, metrics off, no remotes, the git
        email set to commit_author's noreply address (each task's owner comes from it)."""
        for d in ("db", "home", "backup", "restore"):
            shutil.rmtree(self.local / d, ignore_errors=True)
        self.db.mkdir(parents=True)
        (self.local / "home").mkdir()
        self.check_version()
        self._git("init", "-q")  # its own repo, so stealth keeps every file out of git (.git/info/exclude)
        self.run_bd("init", "--stealth", "--prefix", PREFIX, "--non-interactive", "--no-adopt", "--skip-agents",
                    "--skip-hooks", "-q")
        name, email = commit_author(self.root)
        self._git("config", "user.email", email)
        self._git("config", "user.name", name)
        self.run_bd("metrics", "off")
        remotes = subprocess.run(["git", "remote"], cwd=str(self.db), env=self._env(), capture_output=True,
                                 text=True).stdout.split()
        if remotes:
            raise CheckFailed(f"a new database has remotes: {remotes}")

    def head(self) -> str:
        return json.loads(self.run_bd("vc", "status", "--json"))["commit"]

    def export(self) -> bytes:
        return self.run_bd("export").encode("utf-8")

    def db_tasks(self) -> dict:
        return tasks_from_view(self.export())

    def _pack_backup(self) -> bytes:
        bdir = self.local / "backup"
        if not bdir.exists():
            self.run_bd("backup", "init", str(bdir))
        self.run_bd("backup", "sync")
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for p in sorted(bdir.rglob("*")):
                if p.is_file():
                    tar.add(p, arcname=str(p.relative_to(bdir)), recursive=False)
        return buf.getvalue()

    def _restore_backup(self, data: bytes):
        rdir = self.local / "restore"
        shutil.rmtree(rdir, ignore_errors=True)
        rdir.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            tar.extractall(rdir, filter="data")
        self.run_bd("backup", "restore", "--force", str(rdir))

    def _bd_apply(self, old: dict | None, new: dict):
        """Step 6: write ``new`` to the database, mirroring its stage, labels, links, comments and close reason."""
        iid = bd_id(new["id"])
        meta = json.dumps({"ns": new}, sort_keys=True)
        status = STATUS[new["stage"]]
        if old is None:
            args = ["create", "--id", iid, "--title", new["title"], "--metadata", meta, "--actor", new["updated_by"],
                    "--json"]
            if new["labels"]:
                args += ["--labels", ",".join(new["labels"])]
            self.run_bd(*args)
            old_status, old_labels, old_waits, old_comments = "open", list(new["labels"]), [], []
        else:
            old_status, old_labels = STATUS[old["stage"]], old["labels"]
            old_waits, old_comments = old["waits_on"], old["comments"]
            self.run_bd("update", iid, "--metadata", meta, "--actor", new["updated_by"], "--json")
        for name in [n for n in new["labels"] if n not in old_labels]:
            self.run_bd("label", "add", iid, name, "--actor", new["updated_by"])
        for name in [n for n in old_labels if n not in new["labels"]]:
            self.run_bd("label", "remove", iid, name, "--actor", new["updated_by"])
        for w in [w for w in new["waits_on"] if w not in old_waits]:
            factory, _, target = w.rpartition(":")
            if factory in ("", self.factory):  # another factory's task goes through the orchestrator by id
                if target in self.db_tasks():
                    self.run_bd("dep", "add", iid, bd_id(target), "--actor", new["updated_by"])
        for c in new["comments"][len(old_comments):]:
            self.run_bd("comment", iid, c["text"], "--actor", c["actor"])
        if status != old_status:
            if status == "closed":
                self.run_bd("close", iid, "--reason", new["closed_reason"], "--actor", new["updated_by"], "--force")
            else:
                self.run_bd("update", iid, "-s", status, "--actor", new["updated_by"])

    # ---- saving a generation ----------------------------------------------

    def _save(self, st: dict, gen: str, covers: int, replayed) -> dict:
        """Step 7: the backup and the read view under .part names renamed into place, the manifest last. A write's
        generation takes its journal entry's name, so a task's version names both."""
        files = {BACKUP: self._pack_backup(), VIEW: self.export()}
        head = self.head()
        self.fs.mkdir(f"{snap.GEN}/{gen}")
        entries = []
        for fname in (BACKUP, VIEW):
            self.fs.create(f"{snap.GEN}/{gen}/{fname}", files[fname], between=lambda f=fname: self._hook(f"gen_part:{f}"))
            entries.append(snap.file_entry(fname, files[fname]))
        self._hook("before_manifest")
        m = snap.manifest_for(gen, st.get("parent"), covers, replayed, head, entries, self.now_iso())
        self.fs.create(f"{snap.GEN}/{gen}/{snap.MANIFEST}", snap.canonical(m), between=lambda: self._hook("manifest_part"))
        self._hook("after_manifest")
        st["parent"] = gen
        return m

    def conflicts(self, gen: str | None = None) -> list[dict]:
        """Step 9: every complete journal entry off the current line and in no generation of its chain."""
        good, _ = snap.generations(self.fs)
        by_name = {m["generation"]: m for m in good}
        top = by_name.get(gen) if gen else (good[0] if good else None)
        entries, _ = snap.journal(self.fs)
        return snap.conflicts(entries, snap.chain(top, by_name) if top else [])

    # ---- restore ----------------------------------------------------------

    def start(self, lead_number, new_store: bool = False) -> dict:
        """Restore: throw the local database away, restore the newest good generation, replay its own line,
        list the rest as conflicts, and save a new generation in a new epoch. ``new_store`` (the orchestrator
        only) begins an empty store where a start would refuse; it deletes nothing."""
        lead = self.writer(lead_number)
        if new_store and records.need_role(self.ctx) != "orchestrator":
            raise Refused("only the orchestrator begins a new, empty store (--new-store)")
        with self.lock():
            return self._start(int(lead_number), lead, new_store)

    def _listing(self) -> tuple:
        gens = tuple((g, self.fs.read(f"{snap.GEN}/{g}/{snap.MANIFEST}") is not None) for g in self.fs.list(snap.GEN))
        return gens, tuple(self.fs.list(snap.JOURNAL))

    def _settled_listing(self):
        """List, wait out the arrival window, list again; go on only when two listings agree, so a start never
        takes files still on their way for a store with less in it."""
        prev = self._listing()
        for _ in range(ARRIVAL_TRIES):
            self._hook("start_window")
            self.clock.sleep(self.arrival)
            now = self._listing()
            if now == prev:
                return
            prev = now
        raise CheckFailed(f"task-store/ kept changing over {ARRIVAL_TRIES} arrival windows: another writer is "
                          "still saving; start again")

    def has_tasks_elsewhere(self) -> list[str]:
        """What shows this factory already has tasks outside this store: task files, its status files, or a
        plan its status shows running or done."""
        base = self.root / "factories" / self.factory
        found = []
        if sorted((base / "tasks").glob("*.md")):
            found.append(f"task files in factories/{self.factory}/tasks/")
        for p in sorted(base.glob("status*.json")):
            st = records.read_json(p, {}) or {}
            if st.get("tasks") or st.get("current_task"):
                found.append(f"tasks in {p.relative_to(self.root)}")
            elif any((pl or {}).get("status") in ("running", "done") for pl in st.get("plans") or []):
                found.append(f"a running or done plan in {p.relative_to(self.root)}")
        return found

    def _refuse_start(self, why: str):
        raise CheckFailed(f"{why}; nothing restored and nothing deleted. If this store is meant to begin again "
                          "empty, the orchestrator starts it with --new-store (it deletes nothing)")

    def _start(self, lead_number: int, lead: dict, new_store: bool = False) -> dict:
        self._orchestrator_check(None, lead_number)  # before anything is saved: a refused call leaves no file
        self._marker(True)
        self._settled_listing()
        good, flags = snap.generations(self.fs)
        higher = [m for m in good if m["lead_number"] > lead_number]
        if higher:
            raise Refused(f"generation {higher[0]['generation']} is from lead number {higher[0]['lead_number']}, "
                          f"above {lead_number}: this lead was replaced")
        restored, skipped = None, list(flags)
        for m in good:
            got, problems = snap.check_files(self.fs, m, (BACKUP, VIEW))
            if not problems:
                self._fresh_db()
                try:
                    self._restore_backup(got[BACKUP])
                    if self.head() != m["head"]:
                        problems.append("restored head differs from the manifest's")
                    elif self.export() != got[VIEW]:
                        problems.append("restored export differs from its tasks.jsonl")
                except (CheckFailed, tarfile.TarError, OSError, ValueError) as exc:
                    problems.append(f"restore failed: {exc}")
            if problems:
                skipped.append({"generation": m["generation"], "why": "; ".join(problems)})
                continue
            restored = m
            break
        if restored is None and not new_store:
            entries, _ = snap.journal(self.fs)
            copies = good or [f for f in flags if snap.parse(f["generation"]) and f["why"] != "no manifest"]
            if copies or entries:            # something was saved: never begin an empty store over it
                self._refuse_start("no generation of this store checks out (flags: "
                                   + "; ".join(f"{f['generation']}: {f['why']}" for f in skipped)
                                   + f"; {len(entries)} journal entries)")
            elif not flags and self.has_tasks_elsewhere():
                self._refuse_start("task-store/ is empty but this factory already has tasks ("
                                   + "; ".join(self.has_tasks_elsewhere()) + ")")
            # Otherwise a new store, or one whose first save never finished (generations with no manifest and
            # no journal entry): those are skipped and flagged, never deleted.
        if restored is None:
            self._fresh_db()
        # Replay the restored generation's own line, in seq order, stopping at the first gap or base mismatch.
        replayed_seq, replay_conflicts = None, []
        if restored is not None:
            line = snap.line_of(restored["generation"])
            entries, _ = snap.journal(self.fs)
            mine = [e for e in entries if snap.line(e["lead_number"], e["epoch"]) == line and e["seq"] > restored["covers"]]
            expect = restored["covers"] + 1
            tasks = self.db_tasks()
            for e in sorted(mine, key=lambda e: e["seq"]):
                if e["seq"] != expect:
                    break
                try:
                    new = apply(tasks.get(e["task"]), e)
                except (Refused, UsageError, NotFound):
                    break
                self._bd_apply(tasks.get(e["task"]), new)
                tasks[e["task"]] = new
                replayed_seq, expect = e["seq"], e["seq"] + 1
            replay_conflicts = [e["entry"] for e in mine if replayed_seq is None or e["seq"] > replayed_seq]
        st = {"lead": lead_number, "epoch": snap.new_epoch(self.ctx.now), "next_seq": 2,
              "parent": restored["generation"] if restored else None,
              "restored_from_lead": restored["lead_number"] if restored else 0, "lead_role": lead.get("role")}
        replayed = {"line": snap.line_of(restored["generation"]), "seq": replayed_seq} if replayed_seq else None
        self._moved_on(snap.line(lead_number, st["epoch"]), restored["generation"] if restored else None,
                       {k["generation"] for k in skipped})
        m = self._save(st, snap.name(lead_number, st["epoch"], 1), 1, replayed)
        self._save_state(st)
        self._marker(False)
        return {"restored": restored["generation"] if restored else None, "generation": m["generation"],
                "replayed": replayed, "skipped": skipped, "conflicts": self.conflicts(m["generation"]),
                "replay_stopped_at": replay_conflicts[:1]}

    def _moved_on(self, own_line: str, restored: str | None = None, skipped=()):
        """Every writer guards itself before it saves: list again, and if the newest good generation is on
        another line (a later epoch of this number, or a higher number), save nothing. The journal entry, if
        any, stays: a restart replays it or lists it as a conflict under the usual rule. Bad copies (and those a
        restore skipped) don't count, as they are never used."""
        good, _ = snap.generations(self.fs)
        top = None
        for m in good:
            if m["generation"] in skipped or snap.check_files(self.fs, m)[1]:
                continue
            top = m["generation"]
            break
        if top is None:
            return
        if snap.line_of(top) != own_line and top != restored:
            raise Refused(f"the store moved on: restart to restore ({top} is newer than this writer's line "
                          f"{own_line}; nothing was saved)")

    def _ready(self, lead_number: int, lead: dict) -> dict:
        """The local database is this lead's and whole, else restore first (a crash mid-write, a new lead)."""
        st = self.state()
        if st is None or st.get("lead") != lead_number or (self.local / "writing").exists() or not self.db.exists():
            self._start(lead_number, lead)
            st = self.state()
        self._orchestrator_check(st, lead_number)
        return st

    def _orchestrator_check(self, st: dict | None, lead_number: int):
        """The orchestrator writes only under a number no other writer can write under: one ``agents raise-lead``
        gave it (never the first number, 1), above the generation its restore started from, and with nothing in
        the store under that number but its own line. Otherwise the lead and the orchestrator could both write
        under one number, and one's reported write would become a conflict of the other's. With ``st`` None it
        runs before a start, so a refused orchestrator call saves nothing: every file under the number counts as
        another writer's, and the newest good generation must be from a lower number."""
        if records.need_role(self.ctx) != "orchestrator":
            return
        if lead_number < 2:
            raise Refused("the orchestrator writes only under a raised lead number, restored in a new epoch: "
                          "run agents raise-lead first")
        own = snap.line(lead_number, st["epoch"]) if st else None
        names = self.fs.list(snap.GEN) + [n[:-5] for n in self.fs.list(snap.JOURNAL) if n.endswith(".json")]
        others = sorted(n for n in names if (snap.parse(n) or {}).get("lead") == lead_number and snap.line_of(n) != own)
        if others:
            raise Refused(f"lead number {lead_number} is in use by another writer ({others[0]}): the orchestrator "
                          "writes only under a number it alone holds; run agents raise-lead again")
        if st is None:
            good, _ = snap.generations(self.fs)
            below = not good or good[0]["lead_number"] < lead_number
        else:
            below = st.get("restored_from_lead", 0) < lead_number
        if not below:
            raise Refused("the orchestrator writes only under a raised lead number, restored in a new epoch: "
                          "run agents raise-lead first")

    # ---- one write --------------------------------------------------------

    def _write(self, operation: str, task_id: str, fields: dict, lead_number, base) -> dict:
        if self._batch is not None:
            new = self._apply_one(self._batch, operation, task_id, fields, lead_number, base)
            return {"id": task_id, "task": new, "version": new["version"]}
        with self.batch(lead_number) as saved:
            new = self._apply_one(self._batch, operation, task_id, fields, lead_number, base)
        return {"id": task_id, "task": new, "version": new["version"], **saved}

    @contextmanager
    def batch(self, lead_number):
        """Every write inside goes through steps 2 to 6 on its own, journal entry included; steps 7 to 9 (one
        generation that covers them all, one wait) come once, when the block ends. Yields the dict they fill:
        ``generation``, ``conflicts`` and the confirm fields, or nothing when no write was made.

        A block that stops early (a refusal, a crash) saves nothing: its complete entries are in the journal and
        the local database is marked unsaved, so the next call restores and replays them."""
        lead = self.writer(lead_number)                                    # 2. the lead number
        lead_number = int(lead_number)
        saved = {}
        with self.lock():                                                  # 1. the local lock
            st = self._ready(lead_number, lead)
            b = self._batch = {"st": st, "lead": lead_number, "last": None, "writes": 0}
            try:
                yield saved
            finally:
                self._batch = None
            if b["last"] is None:
                return
            name, seq = b["last"]
            self._moved_on(snap.line(lead_number, st["epoch"]))           # before saving: nothing over newer work
            try:                                                           # step 5 once more: a batch can take a while
                if b["writes"] > 1:
                    self.writer(lead_number)
                    self._orchestrator_check(st, lead_number)
            except Refused:
                raise Refused("handed over, not confirmed: read again from the new lead (nothing saved; entries up "
                              f"to {name} stay in the journal)") from None
            m = self._save(st, name, seq, None)                            # 7. a new generation
            self._save_state(st)
            self._marker(False)
            saved["generation"] = m["generation"]
            for push in (getattr(self, "pushes", None) or [])[-1:]:        # a repo home's copy of this save
                saved["pushed"] = push["pushed"]
                saved.update({"push_error": push["error"]} if push.get("error") else {})
            saved["conflicts"] = self.conflicts(m["generation"])           # 9. listed, never applied
        saved.update(self._confirm_wait(saved["generation"]))              # 8. close, then confirm

    def _apply_one(self, b: dict, operation: str, task_id: str, fields: dict, lead_number, base) -> dict:
        """Steps 2 to 6 of one write, under the batch's lock: the task as it is now in the database."""
        st = b["st"]
        self.writer(lead_number)
        if int(lead_number) != b["lead"]:
            raise UsageError(f"a batch has one lead number ({b['lead']}), not {lead_number}")
        current = self.db_tasks().get(task_id)
        seq = int(st["next_seq"])
        entry = snap.entry_for(snap.name(b["lead"], st["epoch"], seq), operation, task_id,
                               records.need_role(self.ctx), self.now_iso(), check_base(base), fields)
        new = apply(current, entry)                                        # 3. refused here if not at its base
        self._hook("before_journal")
        self._marker(True)
        st["next_seq"] = seq + 1
        self._save_state(st)                                               # a seq is never used twice
        data = snap.canonical(entry)
        rel = f"{snap.JOURNAL}/{entry['entry']}.json"
        self.fs.mkdir(snap.JOURNAL)
        self.fs.create(rel, data, between=lambda: self._hook("journal_part"))       # 4. written once
        back = self.fs.read(rel)
        if back is None or hashing.digest(back) != hashing.digest(data):
            raise CheckFailed(f"journal entry {entry['entry']} didn't read back whole")
        self._hook("after_journal")
        try:                                                               # 5. the lead number again
            self.writer(lead_number)
            self._orchestrator_check(st, b["lead"])
        except Refused:
            raise Refused("handed over, not confirmed: read again from the new lead "
                          f"(entry {entry['entry']} stays in the journal)") from None
        self._hook("after_lead_check")
        self._bd_apply(current, new)                                       # 6. the database
        self._hook("after_db")
        b["last"], b["writes"] = (entry["entry"], seq), b["writes"] + 1
        return new

    def _confirm_wait(self, gen: str) -> dict:
        if self.confirm_mode == "wait_15s":
            self._hook("during_wait")
            self.clock.sleep(self.wait_15s)
            return {"confirm": "wait_15s", "waited_s": self.wait_15s}
        deadline = self.clock.now() + self.confirm_wait
        while True:
            self._hook("during_wait")
            c = snap.confirmed_ok(self.fs, gen)
            if c is not None:
                if c.get("result") == "ok":
                    return {"confirm": "second_session", "confirmed": True, "confirmed_by": c["role"]}
                return {"confirm": "second_session", "confirmed": False, "bad": c.get("problems") or [],
                        "note": "a confirming session found this generation bad: a conflict for the lead and the orchestrator"}
            if self.clock.now() >= deadline:
                return {"confirm": "second_session", "confirmed": False, "note": "saved, not confirmed"}
            self.clock.sleep(self.poll)

    # ---- the operations (docs/adapters.md, task_store) --------------------

    def create(self, fields: dict, lead_number, task_id: str | None = None, prior: bool = False) -> dict:
        """``prior``: the caller continues or copies an earlier task, so it may give the PRIOR fields."""
        fields = dict(fields)
        bad = sorted(k for k in fields if k in PRIOR)
        if bad and not prior:
            raise UsageError(f"create sets these itself: {', '.join(bad)}")
        task_id = check_task_id(task_id or fields.pop("id", None))
        if fields.get("factory") not in (None, self.factory):
            raise UsageError(f"this is {self.factory}'s store; its tasks have factory {self.factory}")
        fields["factory"] = self.factory
        return self._write("create", task_id, fields, lead_number, None)

    def check_create(self, task_id, fields: dict) -> None:
        """Refuse what ``create`` would (``prior`` fields allowed), writing nothing."""
        name = snap.name(1, snap.new_epoch(self.ctx.now), 1)
        apply(None, snap.entry_for(name, "create", check_task_id(task_id), "check", self.now_iso(), None, fields))

    def update(self, task_id, lead_number, base, stage=None, blocked=None, unblock=False, sets=None, comment=None):
        f = {k: v for k, v in {"stage": stage, "blocked": blocked, "unblock": unblock or None, "sets": sets or None,
                               "comment": comment}.items() if v is not None}
        return self._write("update", check_task_id(task_id), f, lead_number, base)

    def close(self, task_id, lead_number, base, reason=None):
        return self._write("close", check_task_id(task_id), {"reason": reason or "done"}, lead_number, base)

    def label(self, task_id, lead_number, base, add=None, remove=None):
        f = {k: v for k, v in {"add": add, "remove": remove}.items() if v}
        return self._write("label", check_task_id(task_id), f, lead_number, base)

    def link(self, task_id, lead_number, base, waits_on: str):
        return self._write("link", check_task_id(task_id), {"waits_on": waits_on}, lead_number, base)

    # ---- reads: tasks.jsonl, no bd ----------------------------------------

    def view(self) -> dict:
        """The newest good generation's read view: {generation, tasks, skipped}. Good means its manifest and every
        file it lists check out, so a reader never takes a copy that restore would skip. No database tool is run."""
        good, flags = snap.generations(self.fs)
        skipped = list(flags)
        for m in good:
            got, problems = snap.check_files(self.fs, m)
            if problems:
                skipped.append({"generation": m["generation"], "why": "; ".join(problems)})
                continue
            try:
                tasks = tasks_from_view(got[VIEW])
            except (UnicodeDecodeError, ValueError):
                skipped.append({"generation": m["generation"], "why": "tasks.jsonl unreadable"})
                continue
            return {"generation": m["generation"], "tasks": tasks, "skipped": skipped,
                    "_manifest": m, "_good": good}
        return {"generation": None, "tasks": {}, "skipped": skipped, "_manifest": None, "_good": good}

    def _unconfirmed(self, v: dict) -> set:
        """Task ids whose last change no generation confirmed ok covers (second_session only)."""
        if self.confirm_mode != "second_session" or v["_manifest"] is None:
            return set()
        by_name = {m["generation"]: m for m in v["_good"]}
        ok = {g for g, cs in snap.confirms(self.fs).items() if any(c.get("result") == "ok" for c in cs)}
        chains = [snap.chain(by_name[g], by_name) for g in ok if g in by_name]
        out = set()
        for tid, t in v["tasks"].items():
            p = snap.parse((t.get("version") or {}).get("generation") or "")
            if p is None:
                continue
            e = {"lead_number": p["lead"], "epoch": p["epoch"], "seq": p["seq"]}
            if not any(snap.covered(e, ch) for ch in chains):
                out.add(tid)
        return out

    def list(self, stage=None, blocked=None, label=None) -> dict:
        if stage is not None and stage not in STAGES:
            raise UsageError(f"stage must be one of {', '.join(STAGES)}")
        v = self.view()
        unconfirmed = self._unconfirmed(v)
        rows = []
        for tid in sorted(v["tasks"]):
            t = v["tasks"][tid]
            if stage and t.get("stage") != stage:
                continue
            if blocked is not None and bool(t.get("blocked")) != bool(blocked):
                continue
            if label and label not in (t.get("labels") or []) and label != self.factory:
                continue
            row = {"id": tid, "stage": t.get("stage"), "blocked": t.get("blocked", False),
                   "closed_reason": t.get("closed_reason"), "version": t.get("version")}
            if tid in unconfirmed:
                row["confirmed"] = False
            rows.append(row)
        return {"generation": v["generation"], "tasks": rows, "skipped": v["skipped"]}

    def get(self, task_id) -> dict:
        check_task_id(task_id)
        v = self.view()
        t = v["tasks"].get(task_id)
        if t is None:
            where = f"generation {v['generation']}" if v["generation"] else "an empty store"
            raise NotFound(f"no task {task_id} in {self.factory} ({where})")
        out = {"generation": v["generation"], "task": t, "history": t.get("history") or [], "skipped": v["skipped"]}
        if task_id in self._unconfirmed(v):
            out["confirmed"] = False
        return out

    # ---- confirming (the orchestrator or the steward) ---------------------

    def confirm(self) -> dict:
        """Read every generation not yet confirmed back from this container, check its manifest and files, and
        write one confirm file for each. Only the orchestrator or the steward, never the writing lead."""
        role = records.need_role(self.ctx)
        if role not in CONFIRMERS:
            raise Refused(f"only the orchestrator or the steward confirms generations, not {role}")
        good, flags = snap.generations(self.fs)
        done = snap.confirms(self.fs)
        entries, _ = snap.journal(self.fs)
        own_lines = {snap.line(e["lead_number"], e["epoch"]) for e in entries if e.get("actor") == role}
        st = self.state()
        if st and st.get("epoch"):
            own_lines.add(snap.line(st["lead"], st["epoch"]))       # what this container saved itself
        out = {"confirmed": [], "bad": [], "own": [], "not_there_yet": [f["generation"] for f in flags],
               "health": snap.shared_parents(good)}
        for m in good:
            gen = m["generation"]
            if snap.line_of(gen) in own_lines:                          # never the writer's own read-back
                out["own"].append(gen)
                continue
            if any(c.get("role") == role for c in done.get(gen, [])):
                continue
            _, problems = snap.check_files(self.fs, m)
            rec = {"generation": gen, "role": role, "at": self.now_iso(), "result": "bad" if problems else "ok"}
            if problems:
                rec["problems"] = problems
            try:
                self.fs.mkdir(snap.CONFIRM)
                self.fs.create(snap.confirm_name(gen, role), snap.canonical(rec))
            except snap.Exists:
                continue
            (out["bad"] if problems else out["confirmed"]).append(gen)
        out["conflicts"] = self.conflicts()
        return out


    def health(self) -> dict:
        """What the steward reports, read-only: the generations and their size, those no second session has
        confirmed, those that don't check out (``newer`` when readers would otherwise use it), restores that share
        a parent, the conflicts, and the ``pending`` writes: on the newest save's own line and above what it covers,
        so the lead's next start applies them."""
        good, flags = snap.generations(self.fs)
        current = self.view()["generation"]
        order = [m["generation"] for m in good]
        done = snap.confirms(self.fs)
        bad, unconfirmed = [], [f["generation"] for f in flags]
        for i, gen in enumerate(order):
            _, problems = snap.check_files(self.fs, good[i])
            if problems:
                bad.append({"generation": gen, "why": "; ".join(problems),
                            "newer": current is None or i < order.index(current)})
            elif self.confirm_mode == "second_session" and not any(c.get("result") == "ok" for c in done.get(gen, [])):
                unconfirmed.append(gen)
        lost, pending = self.conflicts(), []
        if good:
            entries, _ = snap.journal(self.fs)
            chain = snap.chain(good[0], {m["generation"]: m for m in good})
            keep = {c["entry"] for c in snap.conflicts(entries, chain, snap.line_of(order[0]), good[0]["covers"])}
            pending = [c["entry"] for c in lost if c["entry"] not in keep]
            lost = [c for c in lost if c["entry"] in keep]
        size = sum(f["size"] for f in (good[0]["files"] if good else []))
        return {"generation": current, "generations": len(good), "newest_bytes": size, "unconfirmed": unconfirmed,
                "bad": bad, "shared_parents": snap.shared_parents(good), "conflicts": lost, "pending": pending}


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------

def _nightshift_yaml(root: Path) -> dict:
    p = Path(root) / "nightshift.yaml"
    return (records.parse_yaml(p.read_text(encoding="utf-8")) or {}) if p.is_file() else {}


def configured_confirm(root) -> str:
    ts = ((_nightshift_yaml(root).get("services") or {}).get("task_store"))
    return (ts.get("confirm") if isinstance(ts, dict) else None) or "second_session"


def commit_author(root) -> tuple[str, str]:
    a = _nightshift_yaml(root).get("commit_author") or {}
    email = a.get("email") or ""
    if not email.endswith("@users.noreply.github.com") and not email.endswith(".noreply.invalid"):
        raise UsageError("nightshift.yaml commit_author needs the code host's noreply address: each task's owner "
                         "is taken from it")
    return a.get("name") or "nightshift", email


def default_local(root: Path, factory: str, role: str | None) -> Path:
    """This container's own disk: one folder per (project root, factory, role), never in project files. A
    role's own folder, so a confirming session in the lead's container never takes the lead's saves for its own."""
    base = Path(os.environ.get("NS_TASK_STORE_LOCAL") or (Path.home() / ".cache" / "nightshift-task-store"))
    key = hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()[:12]
    return base / key / factory / (role or "reader")


def test_waits() -> dict | None:
    """Tests only: NS_TEST_TASK_STORE_WAIT_S shortens every wait. The shipped defaults are 120 and 15 seconds."""
    v = os.environ.get("NS_TEST_TASK_STORE_WAIT_S")
    if not v:
        return None
    s = float(v)
    return {"confirm": s, "wait_15s": s, "arrival": s, "poll": min(POLL_S, max(s / 4, 0.05))}


def store_for(ctx, factory: str):
    """The factory's store for ``services.task_store.home``: project files, or a repo (repo_home.py), which also
    pushes a copy of each save there."""
    ts = (_nightshift_yaml(ctx.root).get("services") or {}).get("task_store")
    if ((ts.get("home") if isinstance(ts, dict) else None) or "project_files") == "project_files":
        return BeadsStore(ctx, factory, waits=test_waits())
    if not (HERE / "repo_home.py").is_file() and "ns_task_store_beads_repo_home" not in sys.modules:
        raise NotEnabled("this version has no repo home for the task store: use home: project_files")
    return _load_beside("repo_home").store_for(ctx, factory, waits=test_waits())


def type_task_kinds(root, factory: str) -> list[str]:
    """The kinds the factory's type adds, for the core's table check (nslib.plans)."""
    return _load_beside("from_plan").shared("adapter").type_task_kinds(root, factory)


def plan_limits(root, factory: str, area: str | None):
    """(scope, provides) for the core's table check (nslib.plans)."""
    return _load_beside("from_plan").shared("adapter").plan_limits(root, factory, area)


# --------------------------------------------------------------------------
# CLI: tasks <subcommand> with this store (ns.py routes here, beads T4)
# --------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(f"{self.prog}: {message}")


def _parse(prog, argv, build):
    p = _Parser(prog=prog, add_help=False)
    p.add_argument("--factory", required=True)
    build(p)
    args, extra = p.parse_known_args(argv)
    if extra:
        raise UsageError(f"{prog}: unknown arguments: {' '.join(extra)}")
    return args


def _writes(p, base=True):
    p.add_argument("--lead-number", type=int)
    if base:
        p.add_argument("--base", required=True, help="GENERATION:SEQ of the task's last change, as get returns it")


def _base(text):
    gen, _, seq = (text or "").rpartition(":")
    if not seq.isdigit():
        raise UsageError(f"--base is GENERATION:SEQ, as get returns the task's version: {text!r}")
    return check_base({"generation": gen, "seq": int(seq)})


def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("tasks needs a subcommand")
    sub, rest = argv[0], argv[1:]

    def store(a):
        return store_for(ctx, a.factory)

    def read(a, fn):
        """A read; the orchestrator confirms what it hasn't yet first, on every call that touches a store."""
        s = store(a)
        did = other.confirm_first(s)
        return {**fn(s), **did}

    other = _load_beside("other_writers")

    if sub == "start":
        def b(p):
            _writes(p, base=False)
            p.add_argument("--new-store", action="store_true")
        a = _parse("tasks start", rest, b)
        return store(a).start(a.lead_number, new_store=a.new_store)
    if sub == "create":
        def b(p):
            _writes(p, base=False)
            p.add_argument("--from", dest="from_path")
            p.add_argument("--set", action="append", default=[])
        a = _parse("tasks create", rest, b)
        if not a.from_path and not a.set:
            raise UsageError("tasks create needs --from FILE or --set")
        fields, body = records.load_input(a.from_path, a.set)
        if body and body.strip():
            fields["body"] = body
        return store(a).create(fields, a.lead_number)
    if sub == "update":
        def b(p):
            _writes(p)
            p.add_argument("id")
            p.add_argument("--stage")
            p.add_argument("--blocked")
            p.add_argument("--unblock", action="store_true")
            p.add_argument("--set", action="append", default=[])
            p.add_argument("--comment")
        a = _parse("tasks update", rest, b)
        return store(a).update(a.id, a.lead_number, _base(a.base), stage=a.stage, blocked=a.blocked,
                               unblock=a.unblock, sets=records.parse_sets(a.set), comment=a.comment)
    if sub == "close":
        def b(p):
            _writes(p, base=False)
            p.add_argument("--base")
            p.add_argument("id")
            p.add_argument("--reason")
            p.add_argument("--end-change")
        a = _parse("tasks close", rest, b)
        if a.end_change:
            if a.lead_number is not None or a.base:
                raise UsageError("tasks close --end-change takes no --lead-number and no --base")
            return other.close_for_end(store(a), a.id, a.end_change, a.reason)
        if not a.base:
            raise UsageError("tasks close needs --base GENERATION:SEQ, as get returns it")
        return store(a).close(a.id, a.lead_number, _base(a.base), a.reason)
    if sub == "label":
        def b(p):
            _writes(p)
            p.add_argument("id")
            p.add_argument("--add")
            p.add_argument("--remove")
        a = _parse("tasks label", rest, b)
        return store(a).label(a.id, a.lead_number, _base(a.base), add=a.add, remove=a.remove)
    if sub == "link":
        def b(p):
            _writes(p)
            p.add_argument("id")
            p.add_argument("--waits-on", required=True)
        a = _parse("tasks link", rest, b)
        return store(a).link(a.id, a.lead_number, _base(a.base), a.waits_on)
    if sub == "list":
        def b(p):
            p.add_argument("--stage")
            p.add_argument("--blocked", action="store_true")
            p.add_argument("--label")
        a = _parse("tasks list", rest, b)
        return read(a, lambda s: s.list(a.stage, True if a.blocked else None, a.label))
    if sub == "get":
        a = _parse("tasks get", rest, lambda p: p.add_argument("id"))
        return read(a, lambda s: other.with_links(s.get(a.id)))
    if sub == "confirm":
        a = _parse("tasks confirm", rest, lambda p: None)
        return store(a).confirm()
    if sub == "health":
        return store(_parse("tasks health", rest, lambda p: None)).health()
    if sub == "conflicts":
        a = _parse("tasks conflicts", rest, lambda p: None)
        return read(a, lambda s: {"conflicts": s.conflicts()})
    if sub == "from-plan":
        def b(p):
            _writes(p, base=False)
            p.add_argument("--plan", required=True)
            p.add_argument("--slug", required=True)
            p.add_argument("--version", type=int, required=True)
        a = _parse("tasks from-plan", rest, b)
        return _load_beside("from_plan").run(store(a), a.plan, a.slug, a.version, a.lead_number)
    if sub == "migrate":
        def b(p):
            _writes(p, base=False)
            p.add_argument("--dry-run", action="store_true")
        a = _parse("tasks migrate", rest, b)
        return other.migrate(store(a), _load_beside("from_plan").own_fields, a.lead_number, a.dry_run)
    raise UsageError(f"unknown subcommand: tasks {sub}")
