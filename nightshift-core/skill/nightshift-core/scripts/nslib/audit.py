"""audit build: AUDIT.md from run records and the ledger (plan steward-full, S11 T2).

Contract: docs/cli.md, "audit build"; the file: docs/formats.md, "AUDIT.md".

One section per factory folder under ``factories/``, then one per factory ended
into ``archive/<name>-<date>/`` (marked ended), then project-level events. Each
factory section lists its runs newest first: the run id, its result, its ledger
event ids, and the approvals and effects those events cite; then the factory's
events that no run record cites (the orchestrator's approvals, a reviewer's
checks, anything a run left out), so every readable ledger event appears. An
event naming a factory with no folder gets a section of its own. A run record or
ledger event that can't be read is listed as unreadable, by path, never
skipped. Only the steward writes it, only when its content changed, and it
carries no time stamp, so a rebuild with nothing new writes nothing. It reads
run records and the ledger and never moves or deletes them.
"""

from __future__ import annotations

import os
import re
import secrets as _secrets
from pathlib import Path

from . import NsError, Refused, UsageError, hashing, records

PATH = "AUDIT.md"
_ARCHIVED = re.compile(r"^(?P<name>.+)-\d{4}-\d{2}-\d{2}(?:-\d+)?$")


def _read(root: Path, p: Path):
    """The record's front matter, or None if it can't be read."""
    try:
        fields, _ = records.read(p)
        return fields if isinstance(fields, dict) else None
    except (NsError, OSError, ValueError, UnicodeDecodeError):
        return None


def _rel(root: Path, p: Path) -> str:
    return p.relative_to(root).as_posix()


def _ledger(root: Path, unreadable: list) -> dict:
    """Every ledger event by id, oldest first. An unreadable file, or one with no kind, is listed."""
    out = {}
    base = root / "ledger"
    for p in sorted(base.glob("*/*.md")) if base.is_dir() else []:
        if p.name.startswith("."):
            continue
        f = _read(root, p)
        if not f or not f.get("kind") or not f.get("id"):
            unreadable.append(_rel(root, p))
            continue
        out[str(f["id"])] = f
    return dict(sorted(out.items(), key=lambda kv: (str(kv[1].get("written_at") or ""), kv[0])))


def _cites(events: list[dict]) -> tuple[list[str], list[str]]:
    """The approvals and effects a run's events cite: approval events and ``approval`` fields; effect ids."""
    approvals, effects = [], []
    for e in events:
        for a in ([e["id"]] if e.get("kind") == "approval" else []) + [e.get("approval")]:
            if isinstance(a, str) and a and a not in approvals:
                approvals.append(a)
        eid = e.get("effect_id")
        if isinstance(eid, str) and eid and eid not in effects:
            effects.append(eid)
    return approvals, effects


def _ids(values) -> str:
    return ", ".join(f"`{v}`" for v in values) if values else "none"


def _event_line(e: dict) -> list[str]:
    approvals, effects = _cites([e])
    line = f"- `{e['id']}` ({e.get('kind')})"
    extra = ([f"approvals {_ids(approvals)}"] if approvals else []) + ([f"effects {_ids(effects)}"] if effects else [])
    return [line + (f": {'; '.join(extra)}" if extra else "")]


def _outside(events: list[dict]) -> list[str]:
    """Events no run record cites, newest first, so nothing in the ledger is left out."""
    if not events:
        return []
    lines = ["", "Events outside a run record:", ""]
    for e in reversed(events):
        lines += _event_line(e)
    return lines


def _runs(root: Path, folder: Path, ledger: dict, unreadable: list, cited: set) -> tuple[list[str], int]:
    rows, bad = [], []
    for p in sorted(folder.glob("runs/*/*.md")):
        if p.name.startswith("."):
            continue
        f = _read(root, p)
        if not f or not f.get("id"):
            bad.append(_rel(root, p))
            continue
        rows.append(f)
    rows.sort(key=lambda r: (str(r.get("written_at") or ""), str(r["id"])), reverse=True)
    lines = []
    for r in rows:
        named = [str(x) for x in r.get("ledger_events") or [] if isinstance(x, (str, int))]
        found = [ledger[i] for i in named if i in ledger]
        missing = [i for i in named if i not in ledger]
        cited.update(e["id"] for e in found)
        approvals, effects = _cites(found)
        result = r.get("result")
        lines.append(f"- run `{r['id']}`, result {result if result is not None else 'open'}")
        lines.append("  - events: " + (", ".join(f"`{e['id']}` ({e.get('kind')})" for e in found) or "none"))
        if missing:
            lines.append(f"  - events not found or unreadable: {_ids(missing)}")
        lines.append(f"  - approvals: {_ids(approvals)}")
        lines.append(f"  - effects: {_ids(effects)}")
    for path in bad:
        unreadable.append(path)
        lines.append(f"- unreadable run record `{path}`")
    return (lines or ["- no runs"]), len(rows)


def _factories(root: Path) -> list[tuple[str, Path, bool]]:
    """(name, folder, ended) for each running factory folder, then each archived one."""
    out = []
    base = root / "factories"
    for d in sorted(base.iterdir()) if base.is_dir() else []:
        if d.is_dir() and not d.name.startswith("."):
            out.append((d.name, d, False))
    arch = root / "archive"
    for d in sorted(arch.iterdir()) if arch.is_dir() else []:
        m = _ARCHIVED.match(d.name)
        if d.is_dir() and m:
            out.append((m["name"], d, True))
    return out


def render(root) -> tuple[str, dict]:
    """The file's text, and counts for the result."""
    root = Path(root)
    unreadable: list[str] = []
    ledger = _ledger(root, unreadable)
    lines = ["# Audit", "",
             "Generated by `ns.py audit build` from run records and the ledger. Never edit it by hand.", ""]
    factories, runs, cited = [], 0, set()
    found = _factories(root)
    sections = []
    for name, folder, ended in found:
        body, n = _runs(root, folder, ledger, unreadable, cited)
        runs += n
        factories.append(name)
        sections.append((name, folder, ended, body))
    # Each factory's events that no run record cites, after its runs. A name with both a running
    # and an archived folder gets them once, in its running section (the first listed).
    placed = set()
    for name, folder, ended, body in sections:
        head = f"## {name}" + (f" (ended, `{_rel(root, folder)}/`)" if ended else "")
        rest = [] if name in placed else [e for e in ledger.values() if e.get("factory") == name and e["id"] not in cited]
        placed.add(name)
        lines += [head, ""] + body + _outside(rest) + [""]
    # A factory named in the ledger with no folder, running or archived: its own section.
    for name in sorted({str(e["factory"]) for e in ledger.values() if e.get("factory")} - placed):
        rest = [e for e in ledger.values() if e.get("factory") == name and e["id"] not in cited]
        if rest:
            lines += [f"## {name} (no folder in factories/ or archive/)", ""] + _outside(rest)[1:] + [""]
    project = [e for e in ledger.values() if not e.get("factory") and e["id"] not in cited]
    lines += ["## Project", ""]
    lines += sum((_event_line(e) for e in reversed(project)), []) or ["- no events"]
    lines.append("")
    if unreadable:
        lines += ["## Unreadable", ""] + [f"- `{p}`" for p in sorted(set(unreadable))] + [""]
    text = "\n".join(lines).rstrip("\n") + "\n"
    return text, {"factories": factories, "runs": runs, "unreadable": sorted(set(unreadable))}


def build(ctx) -> dict:
    """Write AUDIT.md if it changed. Result: path, hash, factories, runs, unreadable, written."""
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "steward":
        raise Refused("only the steward builds AUDIT.md")
    text, counts = render(ctx.root)
    path = Path(ctx.root) / PATH
    written = False
    if not path.is_file() or path.read_text(encoding="utf-8") != text:
        tmp = path.with_name(f".{PATH}.{_secrets.token_hex(4)}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
        written = True
    return {"path": PATH, "hash": hashing.digest(text), **counts, "written": written}


def cli(argv, ctx) -> dict:
    if argv != ["build"]:
        raise UsageError("usage: audit build")
    return build(ctx)
