"""The shared half of a store with a local database (docs/adapters.md, "A store with a local database").

Everything here is about the files in ``factories/<name>/task-store/`` and nothing about Beads: the names of
generations and journal entries, writing a file once, the manifest and its hashes, the one order, coverage and
conflicts, and confirm files. adapter.py runs ``bd``; this module never does, so readers need no ``bd``.

The shared folder keeps no history, lets a rename replace a file and can show a file half-written while it is
being saved (31 Dec tests). So every file is written once, under a name no other writer uses, as a ``.part``
file renamed into a name that doesn't exist yet; nothing here renames over, edits or deletes a file that is
there. A reader checks hashes, so a half-written file is "not there yet", never an error and never read.

``Folder`` is the shared folder on disk. Tests pass a stand-in with the same five methods
(tests/task_store/beads/folder_double.py).
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

from nslib import hashing

NAME_RE = re.compile(r"^L(?P<lead>[1-9][0-9]*)-E(?P<epoch>[0-9]{8}T[0-9]{6}Z[a-z0-9]{4})-S(?P<seq>[1-9][0-9]*)-"
                     r"(?P<nonce>[a-z0-9]{8})$")
LINE_RE = re.compile(r"^L[1-9][0-9]*-E[0-9]{8}T[0-9]{6}Z[a-z0-9]{4}$")
ALNUM = "abcdefghijklmnopqrstuvwxyz0123456789"
GEN, JOURNAL, CONFIRM = "gen", "journal", "confirm"
MANIFEST = "manifest.json"
PART = ".part"


class Exists(Exception):
    """A file of that name is already there: write once means never again."""


# --------------------------------------------------------------------------
# The shared folder
# --------------------------------------------------------------------------

class Folder:
    """``factories/<name>/task-store/`` on disk: list, read, exists, create (written once)."""

    def __init__(self, base: Path):
        self.base = Path(base)

    def list(self, sub: str) -> list[str]:
        """The names in one sub-folder, ``.part`` files left out (they aren't there yet)."""
        d = self.base / sub
        if not d.is_dir():
            return []
        return sorted(p.name for p in d.iterdir() if not p.name.endswith(PART))

    def read(self, rel: str) -> bytes | None:
        try:
            return (self.base / rel).read_bytes()
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            return None

    def exists(self, rel: str) -> bool:
        return (self.base / rel).exists() or (self.base / (rel + PART)).exists()

    def create(self, rel: str, data: bytes, between=None) -> None:
        """Write ``data`` to ``rel`` once: a ``.part`` file, closed, then renamed to a name that isn't there.

        ``between`` is called after the ``.part`` file is closed and before the rename (the crash tests stop
        there). Raises Exists if ``rel`` or its ``.part`` is already there: nothing is ever replaced."""
        path = self.base / rel
        part = self.base / (rel + PART)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raise Exists(rel)
        try:
            with open(part, "xb") as fh:  # exclusive: refused if the .part name is taken
                fh.write(data)
                fh.flush()
        except FileExistsError:
            raise Exists(rel + PART) from None
        if between:
            between()
        if path.exists():  # a rename would replace it: never
            raise Exists(rel)
        part.rename(path)

    def mkdir(self, sub: str) -> None:
        (self.base / sub).mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------
# Names and the one order
# --------------------------------------------------------------------------

def new_epoch(now: datetime) -> str:
    """A restore's epoch: its time and a random part, so two restores never share one."""
    return now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "".join(secrets.choice(ALNUM) for _ in range(4))


def name(lead: int, epoch: str, seq: int) -> str:
    return f"L{int(lead)}-E{epoch}-S{int(seq)}-" + "".join(secrets.choice(ALNUM) for _ in range(8))


def parse(n: str) -> dict | None:
    m = NAME_RE.match(n or "")
    if not m:
        return None
    return {"lead": int(m["lead"]), "epoch": m["epoch"], "seq": int(m["seq"]), "line": line_of(n)}


def line(lead: int, epoch: str) -> str:
    return f"L{int(lead)}-E{epoch}"


def line_of(n: str) -> str:
    return n.split("-S", 1)[0]


def canonical(data: dict) -> bytes:
    return (json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def self_hash(data: dict) -> str:
    return hashing.digest(canonical({k: v for k, v in data.items() if k != "hash"}))


# --------------------------------------------------------------------------
# Generations
# --------------------------------------------------------------------------

def manifest_for(gen: str, parent, covers: int, replayed, head: str, files: list[dict], at: str) -> dict:
    p = parse(gen)
    m = {"generation": gen, "lead_number": p["lead"], "epoch": p["epoch"], "seq": p["seq"], "parent": parent,
         "covers": int(covers), "replayed": replayed, "head": head, "files": files, "written_at": at}
    m["hash"] = self_hash(m)
    return m


def file_entry(fname: str, data: bytes) -> dict:
    return {"name": fname, "size": len(data), "sha256": hashing.digest(data)}


def read_manifest(fs, gen: str) -> tuple[dict | None, str | None]:
    """(manifest, None), or (None, why) for one that is missing, unreadable or fails its own hash."""
    raw = fs.read(f"{GEN}/{gen}/{MANIFEST}")
    if raw is None:
        return None, "no manifest"
    try:
        m = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, "manifest unreadable"
    if not isinstance(m, dict) or m.get("hash") != self_hash(m):
        return None, "manifest fails its hash"
    if m.get("generation") != gen or parse(gen) is None:
        return None, "manifest names another generation"
    p = parse(gen)
    if (m.get("lead_number"), m.get("epoch"), m.get("seq")) != (p["lead"], p["epoch"], p["seq"]):
        return None, "manifest's line and seq differ from its name"
    return m, None


def check_files(fs, m: dict, only: tuple[str, ...] | None = None) -> tuple[dict, list[str]]:
    """({file name: bytes}, problems) for a manifest's files, each checked against its size and sha256."""
    got, problems = {}, []
    for f in m.get("files") or []:
        if only and f.get("name") not in only:
            continue
        data = fs.read(f"{GEN}/{m['generation']}/{f.get('name')}")
        if data is None:
            problems.append(f"{f.get('name')}: missing")
        elif len(data) != f.get("size") or hashing.digest(data) != f.get("sha256"):
            problems.append(f"{f.get('name')}: size or hash differs from the manifest")
        else:
            got[f["name"]] = data
    if only and set(only) - {f.get("name") for f in m.get("files") or []}:
        problems.append(f"manifest lists no {', '.join(sorted(set(only) - set(got)))}")
    return got, problems


def generations(fs) -> tuple[list[dict], list[dict]]:
    """(manifests that check out, flags for the rest), both newest first by the one order. Only the manifest
    and its own hash are read here; a caller checks the files it uses (check_files)."""
    good, flags = [], []
    for gen in fs.list(GEN):
        if parse(gen) is None:
            flags.append({"generation": gen, "why": "not a generation name"})
            continue
        m, why = read_manifest(fs, gen)
        if m is None:
            flags.append({"generation": gen, "why": why})
        else:
            good.append(m)
    return order(good), flags


def order(manifests: list[dict]) -> list[dict]:
    """Newest first: lead number, then epoch (by parent: a line restored from another comes after it), then seq."""
    depth = epoch_depths(manifests)
    return sorted(manifests, key=lambda m: (m["lead_number"], depth.get(line_of(m["generation"]), 0), m["epoch"],
                                            m["seq"], m["covers"]), reverse=True)


def epoch_depths(manifests: list[dict]) -> dict:
    """{line: depth}: a line's depth is one more than the line its first generation was restored from, so one
    lead's epochs form one line in the order of their restores, never by a container's clock."""
    parent_line = {}
    for m in manifests:
        own = line_of(m["generation"])
        if m.get("parent") and line_of(m["parent"]) != own:
            parent_line[own] = line_of(m["parent"])
        else:
            parent_line.setdefault(own, None)
    depth = {}

    def d(ln, seen=()):
        if ln in depth:
            return depth[ln]
        p = parent_line.get(ln)
        depth[ln] = 0 if p is None or p in seen or p not in parent_line else d(p, seen + (ln,)) + 1
        return depth[ln]

    for ln in parent_line:
        d(ln)
    return depth


def shared_parents(manifests: list[dict]) -> list[dict]:
    """Health items: two or more lines restored from one parent (a late listing). The one order puts them by the
    epoch's time, a container's clock, since nothing else orders them; the steward flags them."""
    firsts: dict = {}
    for m in manifests:
        own = line_of(m["generation"])
        if m.get("parent") and line_of(m["parent"]) != own:
            firsts.setdefault(m["parent"], set()).add(own)
    return [{"parent": p, "lines": sorted(ls), "why": "restored from one parent; ordered by the epoch's time"}
            for p, ls in sorted(firsts.items()) if len(ls) > 1]


def chain(m: dict, by_name: dict) -> list[dict]:
    """The manifest and its parents, as far as they are here."""
    out, seen = [], set()
    while m is not None and m["generation"] not in seen:
        out.append(m)
        seen.add(m["generation"])
        m = by_name.get(m.get("parent"))
    return out


def covered(entry: dict, ch: list[dict]) -> bool:
    """Whether a journal entry is held by a generation in this chain: its own line covers it, or a manifest
    lists it as replayed."""
    ln, seq = line(entry["lead_number"], entry["epoch"]), entry["seq"]
    for m in ch:
        if line_of(m["generation"]) == ln and m["covers"] >= seq:
            return True
        r = m.get("replayed")
        if r and r.get("line") == ln and r.get("seq", 0) >= seq:
            return True
    return False


# --------------------------------------------------------------------------
# Journal entries
# --------------------------------------------------------------------------

ENTRY_FIELDS = ("entry", "lead_number", "epoch", "seq", "operation", "task", "actor", "at", "base", "fields")


def entry_for(n: str, operation: str, task: str, actor: str, at: str, base, fields: dict) -> dict:
    p = parse(n)
    return {"entry": n, "lead_number": p["lead"], "epoch": p["epoch"], "seq": p["seq"], "operation": operation,
            "task": task, "actor": actor, "at": at, "base": base, "fields": fields}


def journal(fs) -> tuple[list[dict], list[dict]]:
    """(complete journal entries, flags for files that aren't one), oldest first by line and seq."""
    entries, flags = [], []
    for fname in fs.list(JOURNAL):
        if not fname.endswith(".json") or parse(fname[:-5]) is None:
            flags.append({"entry": fname, "why": "not a journal entry name"})
            continue
        raw = fs.read(f"{JOURNAL}/{fname}")
        try:
            e = json.loads((raw or b"").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            flags.append({"entry": fname, "why": "not complete"})
            continue
        p = parse(fname[:-5])
        if not isinstance(e, dict) or set(e) != set(ENTRY_FIELDS) or e.get("entry") != fname[:-5] \
                or (e.get("lead_number"), e.get("epoch"), e.get("seq")) != (p["lead"], p["epoch"], p["seq"]):
            flags.append({"entry": fname, "why": "not complete"})
            continue
        entries.append(e)
    entries.sort(key=lambda e: (e["lead_number"], e["epoch"], e["seq"]))
    return entries, flags


def conflicts(entries: list[dict], ch: list[dict], pending_line: str | None = None, pending_from: int = 0) -> list[dict]:
    """Every complete entry no generation in the chain holds: listed for the lead and the orchestrator to
    decide, never applied or dropped. Entries on ``pending_line`` above ``pending_from`` are the restore's to
    replay, so they are left out here."""
    out = []
    for e in entries:
        if covered(e, ch):
            continue
        if pending_line and line(e["lead_number"], e["epoch"]) == pending_line and e["seq"] > pending_from:
            continue
        out.append({"entry": e["entry"], "operation": e["operation"], "task": e["task"], "at": e["at"],
                    "why": "off the current line and in no generation"})
    return out


# --------------------------------------------------------------------------
# Confirm files
# --------------------------------------------------------------------------

def confirm_name(gen: str, role: str) -> str:
    return f"{CONFIRM}/{gen}-{role}.json"


def confirms(fs) -> dict:
    """{generation: [confirm file, ...]} for every confirm file that reads whole."""
    out: dict = {}
    for fname in fs.list(CONFIRM):
        raw = fs.read(f"{CONFIRM}/{fname}")
        try:
            c = json.loads((raw or b"").decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if isinstance(c, dict) and c.get("generation") and fname == f"{c['generation']}-{c.get('role')}.json":
            out.setdefault(c["generation"], []).append(c)
    return out


def confirmed_ok(fs, gen: str) -> dict | None:
    """The first confirm file for ``gen``: ok or bad, or None while there is none."""
    for c in confirms(fs).get(gen, []):
        return c
    return None
