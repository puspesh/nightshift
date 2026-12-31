"""The change path: /factory init, type copies, proposals, and applying a change.

Spec, "Setting up and changing a factory": every change takes the same path.

1. Proposal. ``change propose`` writes ``changes/<id>.md`` with the files it
   would write, the diff of the effective rules, its class (tighten or
   loosen, from classify.py) and its hash. ``init`` writes the project's
   first proposal the same way.
2. Validate. A short validator thread runs ``config validate --all --change
   <id> --write-into-change`` (roles/validator.md). No change is applied
   without its output.
3. Class. A tightening applies at once. A loosening waits for an
   ``approval`` ledger event for this change's hash.
4. Apply as a checklist. ``change apply`` runs the steps in order, records
   each one's ``done_at`` in the change file, and stops at the first step
   only the orchestrator can do (start a thread, switch a platform schedule).
   The orchestrator does it and confirms with ``change apply <id> --did
   <step>``. Every step is safe to repeat, so ``change resume`` (run on
   every wake) finishes a half-applied change from its last recorded step.

What the change file holds beyond docs/formats.md's fields (records allow
extra fields): ``base`` (the hash of each file it replaces, when proposed,
so an old proposal can't undo a newer change), ``moves`` (files moved into
nightshift/, such as principles.md at init) and, for a pause or resume,
``pause`` or ``resume`` (exactly which factories, schedules and roles it
covers, so a resume turns back on what the pause turned off). An end or a
remove carries its ``end`` or ``remove`` block (docs/formats.md, "Ending a
factory"), built at propose time, and the nightshift.yaml it leaves behind.

The change's ``hash`` is the one digest over its factory, command, files,
moves and pause, resume, end or remove record. The card shows it; ``change apply``
recomputes it and refuses a change edited after it was proposed.
"""

from __future__ import annotations

import json
import os
import re
import secrets as _secrets
import shutil
import subprocess
import tempfile
from datetime import timedelta
from pathlib import Path

from . import CheckFailed, NotEnabled, NotFound, NsError, Refused, UsageError, hashing, ids, ledger, records
from . import effective as eff

PROJECT = None  # the factory value of a project-level change
OPEN = ("proposed", "approved", "applying")
CLOSED_REQUEST = ("withdrawn", "expired")

_PAUSE = re.compile(r"^/factory\s+([a-z][a-z0-9_-]*)\s+pause\s*$")
_RESUME = re.compile(r"^/factory\s+([a-z][a-z0-9_-]*)\s+resume\s*$")
_INIT = re.compile(r"^/factory\s+init\s*$")
_END = re.compile(r"^/factory\s+([a-z][a-z0-9_-]*)\s+end\s*$")
_REMOVE = re.compile(r"^/factory\s+remove\s*$")
_CHECKED = re.compile(r"Checked hash ([0-9a-f]{64})")
DIFF_MAX = 80  # lines of diff kept in the change file; the files themselves are in its body


# --------------------------------------------------------------------------
# Small helpers


def _orchestrator(ctx):
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "orchestrator":
        raise Refused(f"only the orchestrator runs {getattr(ctx, 'command', '') or 'this'}")


def _canon(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _write_text(path: Path, text: str) -> bool:
    """Write a whole file in place (tmp file, then rename). True if it changed."""
    path = Path(path)
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{_secrets.token_hex(4)}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return True


def _file_hash(path: Path):
    return hashing.digest_file(path) if Path(path).is_file() else None


def _tree_hash(path: Path):
    return hashing.digest_tree(path) if Path(path).is_dir() else None


def is_init(fields: dict) -> bool:
    return fields.get("factory") is None and bool(_INIT.match(str(fields.get("command") or "").strip()))


def change_hash(fields: dict, files: dict[str, str]) -> str:
    """The digest an approval binds to: what the change would do, not when or by whom."""
    data = {
        "factory": fields.get("factory"),
        "command": fields.get("command"),
        "files": files,
        "moves": fields.get("moves") or {},
        "pause": fields.get("pause"),
        "resume": fields.get("resume"),
    }
    for key in ("end", "remove", "schedules_on"):  # only when present, so earlier changes' hashes stay as they were
        if fields.get(key) is not None:
            data[key] = fields[key]
    return hashing.digest(_canon(data))


def _type_files(files: dict, factory: str) -> bool:
    """A change that carries type/type.yaml carries the whole type (docs/formats.md)."""
    return f"factories/{factory}/type/type.yaml" in files


def _factories_in(files: dict, fields: dict) -> list[str]:
    names = set()
    for rel in files:
        parts = Path(rel).parts
        if parts[0] == "factories" and len(parts) >= 3:
            names.add(parts[1])
    if fields.get("factory"):
        names.add(fields["factory"])
    return sorted(names)


def _new_factories(root: Path, names) -> list[str]:
    return [n for n in names if not (eff.factory_dir(root, n) / "factory.yaml").is_file()]


# --------------------------------------------------------------------------
# Type copies (/factory new, update type)


def _git(dir_: Path, *args) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(dir_), *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _source_from_git(type_dir: Path) -> dict | None:
    commit = _git(type_dir, "rev-parse", "HEAD")
    url = _git(type_dir, "remote", "get-url", "origin") or ""
    m = re.search(r"[/:]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$", url)
    if not commit or not m:
        return None
    src = {"repo": m.group(1), "commit": commit}
    tag = _git(type_dir, "describe", "--tags", "--exact-match", "HEAD")
    if tag:
        src["tag"] = tag
    return src


def _source_from_package(type_dir: Path) -> dict | None:
    """A type taken from a packaged skill: the SOURCE.yaml tools/package.py wrote beside SKILL.md."""
    for d in list(type_dir.resolve().parents)[:3]:
        if (d / "SKILL.md").is_file() and (d / "SOURCE.yaml").is_file():
            src = eff.parse_yaml((d / "SOURCE.yaml").read_text(encoding="utf-8")) or {}
            if isinstance(src, dict) and src.get("repo") and src.get("commit"):
                return {k: str(v) for k, v in src.items() if k in ("repo", "commit", "tag")}
    return None


def type_copy(ctx, factory: str, type_dir, source: dict | None = None, change_id: str | None = None,
              excluded=None) -> dict:
    """The files a factory's pinned type copy is made of: type/** plus type.lock.yaml.

    Writes nothing: the files go into a change, and the change's apply
    step writes them. Result: files {relative path: text}, lock_hash.
    """
    records.check_name(factory, "factory", records.FACTORY_RE)
    type_dir = Path(type_dir)
    if not (type_dir / "type.yaml").is_file():
        raise NotFound(f"no type.yaml in {type_dir}")
    out: dict[str, str] = {}
    for p in sorted(type_dir.rglob("*")):
        if not p.is_file() or ".git" in p.relative_to(type_dir).parts:
            continue
        rel = p.relative_to(type_dir).as_posix()
        try:
            out[f"factories/{factory}/type/{rel}"] = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raise UsageError(f"{rel} in the type is not UTF-8 text; a change carries text files only") from None
    with tempfile.TemporaryDirectory(prefix="ns-type-") as tmp:
        t = Path(tmp) / "type"
        for rel, text in out.items():
            dst = t / Path(rel).relative_to(f"factories/{factory}/type")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(text, encoding="utf-8")
        lock_hash = hashing.digest_tree(t)
    tdef = eff.parse_yaml(out[f"factories/{factory}/type/type.yaml"]) or {}
    if not isinstance(tdef, dict) or not tdef.get("type") or not tdef.get("version"):
        raise UsageError("type.yaml needs type and version")
    source = source or _source_from_package(type_dir) or _source_from_git(type_dir)
    if not source:
        raise UsageError("can't tell where the type comes from: give type_source {repo, commit} "
                         "(the master repo and its commit)")
    lock = {"type": tdef["type"], "version": str(tdef["version"]), "source": source,
            "hash": lock_hash, "locked_at": records.now_iso(ctx)}
    if change_id:
        lock["change"] = change_id
    if excluded:
        lock["excluded_principles"] = excluded
    out[f"factories/{factory}/type.lock.yaml"] = records.dump_yaml(lock)
    return {"files": out, "lock_hash": lock_hash}


# --------------------------------------------------------------------------
# Proposals


def _check_paths(files: dict, factory: str | None):
    for rel in files:
        parts = Path(rel).parts
        if factory is None:
            if parts[0] == "factories":
                raise UsageError(f"a project change can't carry {rel}; use --factory")
        elif rel != "nightshift.yaml" and parts[:2] != ("factories", factory):
            raise UsageError(f"a change to factory {factory} carries only its own files and nightshift.yaml, "
                             f"not {rel}")
        if parts[0] in ("ledger", "status", "requests", "agents", "steward", "changes") or (
                len(parts) >= 3 and parts[0] == "factories" and parts[2] in
                ("changes", "runs", "intake", "tasks", "status.json", "POLICY.md")):
            raise UsageError(f"{rel} is a record or a generated file, not config")


def _pause_record(root: Path, names: list[str]) -> dict:
    """What a pause turns off: each factory's schedules that are on, and its live threads."""
    sched = records.read_json(root / "status" / "schedules.json", {}) or {}
    on = [s["id"] for s in sched.get("schedules") or [] if s.get("factory") in names and s.get("on")]
    live = [a["role"] for a in records.load_agents(root) if a.get("factory") in names]
    return {"factories": names, "schedules": sorted(on), "roles": sorted(live)}


def paused(root) -> dict[str, str]:
    """{factory: id of the pause change in force}. Read from applied changes, oldest first."""
    root = Path(root)
    state: dict[str, str] = {}
    for ev in ledger.events(root, kind="change"):
        cid = ev.get("change")
        try:
            fields, _, _, _ = eff.read_change(root, cid)
        except NotFound:
            continue
        if fields.get("pause"):
            for f in fields["pause"].get("factories") or []:
                state[f] = cid
        elif fields.get("resume"):
            for f in fields["resume"].get("factories") or []:
                state.pop(f, None)
    return state


def _resume_record(root: Path, factory: str) -> dict:
    pid = paused(root).get(factory)
    if not pid:
        raise Refused(f"factory {factory} isn't paused")
    pf, _, _, _ = eff.read_change(root, pid)
    pause = pf.get("pause") or {}
    roles = {a["role"] for a in records.load_agents(root) if a.get("factory") == factory}
    return {"of": pid, "factories": [factory],
            "schedules": [s for s in pause.get("schedules") or [] if s.startswith(f"{factory}:")],
            "roles": [r for r in pause.get("roles") or [] if r in roles]}


def _flatten(value, prefix="") -> dict[str, str]:
    out = {}
    if isinstance(value, dict) and value:
        for k in sorted(value, key=str):
            out.update(_flatten(value[k], f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(value, list) and value and any(isinstance(x, (dict, list)) for x in value):
        for i, v in enumerate(value):
            out.update(_flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = _canon(value)
    return out


def _diff_lines(before, after, prefix: str) -> list[str]:
    b, a = _flatten(before or {}, prefix), _flatten(after or {}, prefix)
    lines = []
    for k in sorted(set(b) | set(a)):
        if b.get(k) != a.get(k):
            lines.append(f"{k}: {b.get(k, '(none)')} -> {a.get(k, '(none)')}")
    return lines


def _rules(root, factory, change=None):
    try:
        return eff.effective(root, factory, change)[0]
    except NotFound:
        return None


def diff_text(root: Path, cid: str, fields: dict, files: dict) -> str:
    """The effective rules before and after, one changed value per line."""
    lines: list[str] = []
    if "nightshift.yaml" in files and not end_blocks(fields):
        before = eff.read_yaml_if(root / "nightshift.yaml") or {}
        after = eff.parse_yaml(files["nightshift.yaml"]) or {}
        lines += _diff_lines(before, after, "nightshift")
    for name in _factories_in(files, fields):
        if (not files and not fields.get("pause") and not fields.get("resume")) or end_blocks(fields):
            break
        if any(r.startswith(f"factories/{name}/") for r in files):
            lines += _diff_lines(_rules(root, name), _rules(root, name, cid), f"factories.{name}")
    for rel in sorted(files):
        if rel != "nightshift.yaml" and not rel.startswith("factories/"):
            lines.append(f"{rel}: {'new file' if not (root / rel).is_file() else 'changed'}")
    if fields.get("pause"):
        p = fields["pause"]
        lines.append(f"pause {', '.join(p['factories']) or '(no factories)'}: schedules off "
                     f"{', '.join(p['schedules']) or '(none)'}; threads told to stop {', '.join(p['roles']) or '(none)'}")
    if fields.get("resume"):
        r = fields["resume"]
        lines.append(f"resume {', '.join(r['factories'])} (pause {r['of']}): schedules on "
                     f"{', '.join(r['schedules']) or '(none)'}")
    for end in end_blocks(fields):
        lines.append(_end_summary(end))
    if fields.get("remove"):
        r = fields["remove"]
        lines.append(f"remove: schedules off {', '.join(r['schedules']) or '(none)'}; end {', '.join(r['agents']) or '(none)'}; "
                     f"{len(r['todos'])} setup to-do(s) to undo outside")
    if not lines:
        lines = ["(no change to the effective rules)"]
    if len(lines) > DIFF_MAX:
        lines = lines[:DIFF_MAX] + [f"... and {len(lines) - DIFF_MAX} more lines; the files are in the body"]
    return "\n".join(lines)


def _schedule_keys(rules: dict | None, project: bool) -> list[str]:
    if not rules:
        return []
    if project:
        return [f"steward {rules.get(k)}" for k in STEWARD_SCHEDULES if rules.get(k)]
    return sorted(_canon(t) for t in rules.get("triggers") or [] if t.get("kind") == "schedule")


STEWARD_SCHEDULES = ("steward", "daily_report", "weekly_review")


def schedules_switched_on(root: Path, fields: dict, files: dict) -> list[str]:
    """The steward schedule keys a change switches on (decision D1 of core-follow-ups-2), worked out
    by ``change propose`` from the change's own files.

    Init switches on every key its nightshift.yaml sets, since the owner approved init's card. Any
    other change switches on a key only when its nightshift.yaml sets it to a time the project's
    nightshift.yaml doesn't have. A time already in the config is never switched on by itself. The
    base check at apply makes sure nightshift.yaml is still the one this was worked out from.
    """
    if "nightshift.yaml" not in files:
        return []
    before = {} if is_init(fields) else (eff.read_yaml_if(root / "nightshift.yaml") or {})
    after = records.parse_yaml(files["nightshift.yaml"]) or {}
    return [k for k in STEWARD_SCHEDULES if after.get(k) and str(after[k]) != str(before.get(k) or "")]


def switched_on(root) -> dict[str, str]:
    """Steward schedule key -> the applied change that switched it on, as the config now stands.

    Changes count in ledger order, and an init starts over. A change counts only when its file still
    hashes to the hash its ledger event carries (``schedules_on`` is inside the hash), so a value
    written into a change file by hand never switches a schedule on. A /factory remove doesn't clear the keys:
    its schedules stay listed, switched off, as with any remove (``removed``). A rolled-back change
    counts for nothing. ``status rebuild`` and the steward's schedules check both read this.
    """
    on: dict[str, str] = {}
    for ev in ledger.events(Path(root), kind="change"):
        try:
            fields, _, files, _ = eff.read_change(root, ev.get("change"))
        except NotFound:
            continue
        if is_init(fields):
            on = {}
        if change_hash(fields, files) != ev.get("hash"):
            continue
        if fields.get("status") == "rolled-back":
            continue
        for k in fields.get("schedules_on") or []:
            if k in STEWARD_SCHEDULES:
                on[k] = ev.get("change")
    return on


def plan_steps(root: Path, cid: str, fields: dict, files: dict) -> list[dict]:
    """The apply checklist for this change. ``by`` is ns (this script) or orchestrator."""
    names = _factories_in(files, fields)
    new = _new_factories(root, names) if files else []
    init = is_init(fields)
    steps = [("ledger", "ns", "ledger event with the approved files")]
    if end_blocks(fields):
        return [{"do": d, "by": b, "step": s, "done_at": None} for d, b, s in steps + end_steps(fields)]
    if fields.get("pause") or fields.get("resume"):
        steps.append(("status", "ns", "rebuild status/schedules.json (a paused factory's schedules are off)"))
    if fields.get("pause"):
        p = fields["pause"]
        steps += [("stop-runs", "orchestrator",
                   f"tell these threads to finish their current step and stop: {', '.join(p['roles']) or 'none'}"),
                  ("schedules-off", "orchestrator",
                   f"switch off these platform schedules: {', '.join(p['schedules']) or 'none'}")]
    elif fields.get("resume"):
        r = fields["resume"]
        steps += [("schedules-on", "orchestrator",
                   f"switch these platform schedules back on: {', '.join(r['schedules']) or 'none'}"),
                  ("restart-runs", "orchestrator",
                   f"tell these threads they may go on: {', '.join(r['roles']) or 'none'}")]
    else:
        steps.append(("files", "ns", "write the files"))
        if fields.get("moves"):
            steps.append(("moves", "ns", "leave a pointer where each moved file was"))
        if names:
            steps.append(("policy", "ns", f"render POLICY.md for {', '.join(names)}"))
        steps.append(("status", "ns", "rebuild status/schedules.json and tools.json"))
        before = [] if init else _schedule_keys(eff.read_yaml_if(root / "nightshift.yaml"), True) + sum(
            (_schedule_keys(_rules(root, n), False) for n in names), [])
        with eff.overlay(root, cid) as after_root:
            after = _schedule_keys(eff.read_yaml_if(after_root / "nightshift.yaml"), True) + sum(
                (_schedule_keys(_rules(after_root, n), False) for n in names), [])
        sched = before != after
        if sched:
            steps.append(("schedules-off", "orchestrator",
                          "create or update the platform schedules for this change, switched off, "
                          "to match status/schedules.json"))
        if init or new:
            steps.append(("agents", "orchestrator",
                          "start the standing threads and record each with agents set"))
            steps.append(("todos", "orchestrator",
                          "raise the setup to-dos from setup todos as todo requests"))
        if not init and set(names) - set(new):
            steps.append(("notify", "orchestrator",
                          "message the factory's live threads with the new policy hash"))
        steps.append(("active", "ns", "mark the change active"))
        if sched:
            steps.append(("schedules-on", "orchestrator", "switch the change's platform schedules on"))
        return [{"do": d, "by": b, "step": s, "done_at": None} for d, b, s in steps]
    steps.append(("active", "ns", "mark the change active"))
    return [{"do": d, "by": b, "step": s, "done_at": None} for d, b, s in steps]


def _base(root: Path, files: dict, factory: str | None) -> dict:
    base = {rel: _file_hash(root / rel) for rel in files}
    for name in _factories_in(files, {"factory": factory}):
        if _type_files(files, name):
            base[f"factories/{name}/type/"] = _tree_hash(eff.factory_dir(root, name) / "type")
    return base


def propose(ctx, factory: str | None, fields: dict, body: str, moves: dict | None = None) -> dict:
    """Write a change file from the command's input. Result: id, path, hash, class."""
    _orchestrator(ctx)
    root = Path(ctx.root)
    if not (root / "nightshift.yaml").is_file():
        raise NotFound("no nightshift.yaml: run /factory init first")
    if "moves" in fields:
        raise UsageError("moves is set only by init")
    command = str(fields.get("command") or "").strip()
    if not command:
        raise UsageError("a change needs command: the command text as typed")
    if factory is not None:
        records.check_name(factory, "factory", records.FACTORY_RE)
    if factory is None and _INIT.match(command):
        waiting = waiting_init(root)
        if waiting:
            raise Refused(f"init change {waiting} is still waiting: apply or reject it before proposing another")
    files = eff.files_from_body(body)
    _check_paths(files, factory)
    cid = ids.new_id(ctx.role, now=ctx.now)
    data = {"short": fields.get("short") or command[:40], "factory": factory, "command": command,
            "requested_by": fields.get("requested_by") or ctx.role}

    m_pause, m_resume = _PAUSE.match(command), _RESUME.match(command)
    m_end, m_remove = _END.match(command), _REMOVE.match(command)
    if m_end or m_remove:
        if files:
            raise UsageError("an end or a remove carries no files: it records what it switches off")
        ns = eff.read_yaml(root / "nightshift.yaml") or {}
        listed = [n for n in ns.get("factories") or [] if isinstance(n, str)]
        if m_end:
            if m_end.group(1) != factory:
                raise UsageError(f"the command ends {m_end.group(1)}; give --factory {m_end.group(1)}")
            if factory not in listed:
                raise NotFound(f"no factory {factory!r} in nightshift.yaml")
            if "condition_met" in fields:
                raise UsageError("condition_met isn't given: the proposal runs factory end-check itself")
            data["end"] = end_block(ctx, factory, fields.get("docs_to"), fields.get("tasks_to"))
            left = [n for n in listed if n != factory]
        else:
            if factory is not None:
                raise UsageError("/factory remove is a project change: use --project")
            data["remove"] = remove_block(ctx, listed, fields.get("docs_to"))
            left = []
        files = {"nightshift.yaml": records.dump_yaml({**ns, "factories": left})}
    elif m_pause:
        if files:
            raise UsageError("a pause carries no files")
        who = m_pause.group(1)
        if who == "all":
            if factory is not None:
                raise UsageError("/factory all pause is a project change: use --project")
            names = [n for n in (eff.read_yaml(root / "nightshift.yaml") or {}).get("factories") or []
                     if n not in paused(root)]
        else:
            if who != factory:
                raise UsageError(f"the command pauses {who}; give --factory {who}")
            if factory in paused(root):
                raise Refused(f"factory {factory} is already paused")
            names = [factory]
        data["pause"] = _pause_record(root, names)
    elif m_resume:
        if files or m_resume.group(1) != factory:
            raise UsageError("a resume carries no files and needs --factory <the factory it names>")
        data["resume"] = _resume_record(root, factory)
    else:
        type_from = fields.get("type_from")
        if type_from:
            if factory is None:
                raise UsageError("type_from needs --factory")
            old_lock = eff.read_yaml_if(eff.factory_dir(root, factory) / "type.lock.yaml") or {}
            copy = type_copy(ctx, factory, type_from, fields.get("type_source"), cid,
                             fields.get("excluded_principles") or old_lock.get("excluded_principles"))
            files.update(copy["files"])
        if factory is not None:
            ns = eff.read_yaml(root / "nightshift.yaml") or {}
            fac_rel = f"factories/{factory}/factory.yaml"
            if not (root / fac_rel).is_file() and fac_rel not in files:
                files[fac_rel] = records.dump_yaml({"factory": factory})
            if factory not in (ns.get("factories") or []) and "nightshift.yaml" not in files:
                ns = dict(ns)
                ns["factories"] = list(ns.get("factories") or []) + [factory]
                files["nightshift.yaml"] = records.dump_yaml(ns)
        if not files:
            raise UsageError("the change carries no files: put each new file in the body as a fenced block "
                             "with path=<path under nightshift/>")
        if moves:
            data["moves"] = moves
        # Worked out here, never taken from the request, and inside the hash: the owner's approval
        # covers the schedules the change switches on, and an edit to the field breaks the hash.
        data["schedules_on"] = schedules_switched_on(root, data, files)
    data["base"] = _base(root, files, factory)
    data["hash"] = change_hash(data, files)
    data.update({"diff": "(computed below)", "class": "loosen", "class_rule": "unlisted", "status": "proposed",
                 "steps": []})
    stamped = records.stamp(data, ctx, cid)
    # An end's change file lives in the project's changes/: the factory folder moves to archive/
    # while the change still has steps to record.
    path = (eff.factory_dir(root, factory) if factory and not data.get("end") else root) / "changes" / f"{cid}.md"
    file_body = "## Proposed files\n\n" + (eff.files_to_body(files) if files else "(none)\n")
    ids.write_new(path, records.join_front_matter(stamped, file_body))
    # Class, diff and steps need the change file in place (they read it through the overlay).
    from . import classify
    cls = classify.classify(root, cid)
    stamped.update({"diff": diff_text(root, cid, stamped, files), "class": cls["class"],
                    "class_rule": cls["class_rule"], "steps": plan_steps(root, cid, stamped, files)})
    _save(path, stamped, file_body)
    return {"id": cid, "path": records.rel(ctx, path), "hash": stamped["hash"], "short": hashing.short(stamped["hash"]),
            "class": cls["class"], "class_rule": cls["class_rule"], "diff": stamped["diff"]}


def _save(path: Path, fields: dict, body: str):
    """The change file is the one record the change path rewrites as it goes."""
    _write_text(path, records.join_front_matter(fields, body))


def _load(root: Path, cid: str):
    fields, body, files, path = eff.read_change(root, cid)
    return fields, body, files, path


# --------------------------------------------------------------------------
# /factory init


def waiting_init(root) -> str | None:
    """The id of an init change that was proposed and not applied (nor rejected, expired or rolled back)."""
    root = Path(root)
    started = {e.get("change") for e in ledger.events(root, kind="change")}
    for p in sorted((root / "changes").glob("*.md")) if (root / "changes").is_dir() else []:
        try:
            fields, _ = records.read(p)
        except NsError:
            continue
        if is_init(fields) and fields.get("id") not in started and \
                fields.get("status") not in ("rolled-back", "rejected", "expired"):
            return fields.get("id")
    return None


def init(ctx, fields: dict, body: str) -> dict:
    """Create nightshift/ with its folders and empty status files, and propose the init change."""
    root = Path(ctx.root)
    again = root.exists()
    if again and removed(root) is None:
        raise Refused(f"{root.name}/ already exists: nightshift is set up here")
    waiting = waiting_init(root) if again else None
    if waiting:
        raise Refused(f"init change {waiting} is still waiting: apply or reject it before proposing another")
    files = eff.files_from_body(body)
    if "nightshift.yaml" not in files:
        raise UsageError("init needs nightshift.yaml in the body, as a fenced block with path=nightshift.yaml")
    extra = sorted(set(files) - {"nightshift.yaml", "principles.md"})
    if extra:
        raise UsageError(f"init carries only nightshift.yaml and principles.md, not {', '.join(extra)}")
    moves = {}
    old = root.parent / "principles.md"
    if again:
        # After /factory remove, nightshift/ and its ledger stay; principles.md was moved in the first time.
        if "principles.md" not in files and (root / "principles.md").is_file():
            files["principles.md"] = (root / "principles.md").read_text(encoding="utf-8")
    else:
        if "principles.md" not in files and old.is_file():
            files["principles.md"] = old.read_text(encoding="utf-8")
        if old.is_file():
            moves["principles.md"] = "../principles.md"
    created = []
    for d in ("changes", "factories", "requests", "ledger", "status", "agents", "steward", "context"):
        (root / d).mkdir(parents=True, exist_ok=True)
        created.append(f"{d}/")
    empty = {"agents": {"agents": []}, "schedules": {"schedules": []}, "tools": {"tools": []},
             "waiting": {"items": [], "plan_prs": [], "pending_checks": [], "queued": []}}
    for name, data in empty.items():
        if again and (root / "status" / f"{name}.json").is_file():
            continue  # kept from before the remove (ended agents stay listed); rebuilt on apply
        records.write_json_if_changed(root / "status" / f"{name}.json", data, ctx)
        created.append(f"status/{name}.json")
    if again:
        # The remove ended the steward; init starts it again under its own name.
        from . import status
        if any(a.get("role") == "steward" and a.get("state") == records.ENDED
               for a in records.load_agents(root, include_ended=True)):
            status.agents_remove(ctx, "steward")
    # nightshift.yaml is written now (docs/cli.md), so records written before the init card is
    # answered have a project policy hash. Nothing runs on it until the init change is applied:
    # no steward, no schedules, no factories. The change carries it too, as its approved copy.
    _write_text(root / "nightshift.yaml", files["nightshift.yaml"])
    created.append("nightshift.yaml")
    out = propose(ctx, None, {"command": "/factory init", "short": fields.get("short") or "Set up nightshift"},
                  eff.files_to_body(files), moves=moves)
    return {"created": created, "change": out["id"], "hash": out["hash"], "short": out["short"],
            "class": out["class"], "diff": out["diff"]}


# --------------------------------------------------------------------------
# /factory <name> end and /factory remove (docs/formats.md, "Ending a factory")
#
# The end block is built here, when the change is proposed, and the card shows it:
# applying acts on its lists and nothing else. Each step is safe to repeat.

_DONE_STAGE = "done"


def end_blocks(fields: dict) -> list[dict]:
    """The end blocks a change carries: its own, or one per factory of a remove."""
    if fields.get("end"):
        return [fields["end"]]
    if fields.get("remove"):
        return list(fields["remove"].get("ends") or [])
    return []


def _end_summary(end: dict) -> str:
    handed = [t for t in end["tasks"] if t["to"] != "close"]
    return (f"end {end['factory']}: {len(handed)} task(s) handed over, {len(end['tasks']) - len(handed)} closed; "
            f"{len(end['requests'])} request(s) withdrawn; {len(end['effects'])} pending check(s) handed over; "
            f"schedules off {', '.join(end['schedules']) or '(none)'}; tool grants removed "
            f"{', '.join(end['tools']) or '(none)'}; {len(end['outside'])} outside to-do(s); "
            f"{len(end['docs'])} doc(s); {len(end['announcements'])} announcement(s) and "
            f"{len(end['agents'])} agent(s) ended; folder archived")


def _condition(ctx, factory: str) -> dict | None:
    """factory end-check's result, run now, for a temporary factory; None for one that isn't."""
    from . import endcheck
    return endcheck.check(ctx, factory)["condition_met"]


def _task_store(ctx, factory):
    """The factory's task store module, or None when the project has none."""
    from . import adapters
    try:
        return adapters.resolve(ctx, "task_store", factory)[3]
    except NotEnabled:
        return None


def _open_tasks(ctx, store, factory) -> list[dict]:
    if store is None:
        return []
    return [t for t in store.cli(["list", "--factory", factory], ctx)["tasks"]
            if t.get("stage") != _DONE_STAGE and not t.get("closed_reason")]


def _receivers(ctx, store, factory: str, mine: set, others: list[str]) -> dict:
    """{task id: factory}: another factory's open task that waits on one of ours receives it."""
    out = {}
    for other in others:
        for t in _open_tasks(ctx, store, other):
            got = store.cli(["get", t["id"], "--factory", other], ctx)["task"]
            for link in got.get("links") or []:
                if isinstance(link, dict) and link.get("factory") == factory and link.get("task") in mine:
                    out.setdefault(link["task"], other)
    return out


def _open_requests(root: Path, factory: str) -> list[dict]:
    """Requests of the factory that are still open, approved to-dos the owner hasn't done included."""
    evs = ledger.events(root)
    closed = {e.get("request") for e in evs if e.get("kind") in ("answer", "withdrawn", "expired")}
    approved = {e.get("request") for e in evs if e.get("kind") == "approval"}
    asked = {e.get("request"): e for e in evs if e.get("kind") == "asked"}
    out = []
    for p in sorted((root / "requests").glob("*.md")) if (root / "requests").is_dir() else []:
        req, _ = records.read(p)
        rid = req.get("id")
        if req.get("factory") != factory or rid in closed or (req.get("kind") == "approval" and rid in approved):
            continue
        a = asked.get(rid) or {}
        out.append({"request": rid, "number": a.get("number"), "kind": req.get("kind"), "card": a.get("card")})
    return out


def _outside(ctx, factory: str, rules: dict) -> list[dict]:
    """Rows a service of the factory declares outside nightshift, and a look for what its tools left behind."""
    from . import adapters
    out = []
    for name, tool in sorted((rules.get("tools") or {}).items()):
        role = tool.get("role") if isinstance(tool, dict) else None
        if not role:
            continue
        try:
            man = adapters.manifest(adapters.find(role, tool.get("adapter") or adapters.name_for(ctx, role)))
        except (NotEnabled, NotFound):
            man = {}
        for row in man.get("outside_rows") or []:
            out.append({"kind": "service-row", "what": str(row), "service": role, "ref": None})
        if "create_branch" in (man.get("operations") or []):
            # No code host adapter lists branches or draft PRs yet, so the owner looks.
            out.append({"kind": "look", "what": f"Look for open branches and draft PRs the factory left through {name}",
                        "service": role, "ref": None})
    from .setup_todos import relay_rows  # a factory that takes alerts has rows in the relay's route table
    if rows := relay_rows(ctx.root, factory, rules):
        out.append({"kind": "service-row", "service": "relay", "ref": None, "what": "Remove the route-table rows "
                    f"for {factory} ({', '.join(r['monitor'] for r in rows)}) from the relay, then redeploy it"})
    return out


def _docs(root: Path, factory: str, roles: list[str], docs_to: dict | None) -> list[dict]:
    """Context docs in the factory's folder and its agents' checkpoints: handed to a named role or archived."""
    docs_to = docs_to or {}
    paths = sorted(p.relative_to(root).as_posix()
                   for p in (eff.factory_dir(root, factory) / "context").rglob("*") if p.is_file())
    paths += [f"agents/{r}/state.md" for r in roles if (root / "agents" / r / "state.md").is_file()]
    for path, to in docs_to.items():
        if path not in paths:
            raise UsageError(f"docs_to names {path}, which isn't one of the factory's docs or checkpoints")
        records.check_name(to, "role", records.NAME_RE)
    return [{"path": p, "action": "hand-over", "to": docs_to[p]} if p in docs_to else
            {"path": p, "action": "archive", "to": None} for p in paths]


def end_block(ctx, factory: str, docs_to=None, tasks_to=None) -> dict:
    """Everything ending the factory touches, and where each item goes.

    ``condition_met`` is factory end-check's result, run here, so the class rests on the check and not on
    what the proposal says. An open task goes to the factory whose open task links to it (waits on it), else it closes;
    ``tasks_to`` ({task id: factory}, from the proposal) names a receiver for any other.
    """
    from . import announce, effects
    root = Path(ctx.root)
    rules = _rules(root, factory) or {}
    listed = [n for n in (eff.read_yaml(root / "nightshift.yaml") or {}).get("factories") or [] if n != factory]
    store = _task_store(ctx, factory)
    tasks = _open_tasks(ctx, store, factory)
    to = _receivers(ctx, store, factory, {t["id"] for t in tasks}, listed) if tasks else {}
    for tid, other in (tasks_to or {}).items():
        if tid not in {t["id"] for t in tasks}:
            raise UsageError(f"tasks_to names {tid}, which isn't an open task of {factory}")
        if other not in listed:
            raise UsageError(f"tasks_to hands {tid} to {other}, which isn't another factory in nightshift.yaml")
        to[tid] = other
    pending = effects.open_effects(ctx, factory)
    sched = records.read_json(root / "status" / "schedules.json", {}) or {}
    agents = [a["role"] for a in records.load_agents(root) if a.get("factory") == factory]
    anns = [a["id"] for a in announce.all_announcements(root, ctx.now) if a["state"] == "active"
            and (a.get("audience") == f"factory:{factory}" or a.get("audience") in {f"role:{r}" for r in agents})]
    return {
        "factory": factory,
        "condition_met": _condition(ctx, factory),
        "tasks": [{"task": t["id"], "to": to.get(t["id"], "close")} for t in tasks],
        "requests": _open_requests(root, factory),
        "effects": [{"effect": e["effect_id"], "effect_type": e["effect_type"], "to": "orchestrator"}
                    for e in pending["unchecked"] + pending["due"]],
        "schedules": sorted(s["id"] for s in sched.get("schedules") or [] if s.get("factory") == factory and s.get("on")),
        "tools": sorted(rules.get("tools") or {}),
        "outside": _outside(ctx, factory, rules),
        "docs": _docs(root, factory, agents, docs_to),
        "announcements": sorted(anns),
        "agents": sorted(agents),
    }


def remove_block(ctx, factories: list[str], docs_to=None) -> dict:
    """An end per factory, every schedule, the steward, and the setup to-dos to undo outside."""
    from . import setup_todos
    root = Path(ctx.root)
    sched = records.read_json(root / "status" / "schedules.json", {}) or {}
    todos, seen = [], set()
    for scope in [None, *factories]:
        for t in setup_todos.todos(ctx, scope)["todos"]:
            if (t.get("request") or t.get("done")) and t["topic"] not in seen:
                seen.add(t["topic"])  # a step two factories share (an adapter's) is undone once
                todos.append({"topic": t["topic"], "undo": f"Undo outside what this setup step did: {t['text']}"})
    steward = [a["role"] for a in records.load_agents(root) if a.get("role") == "steward"]
    return {"ends": [end_block(ctx, f, docs_to) for f in factories],
            "schedules": sorted(s["id"] for s in sched.get("schedules") or [] if s.get("on")),
            "agents": steward, "todos": todos}


def end_steps(fields: dict) -> list[tuple]:
    """The apply checklist of an end or a remove, in the design's order. (do, by, step)."""
    remove = fields.get("remove")
    steps = []
    for end in end_blocks(fields):
        f = end["factory"]
        sfx = f":{f}" if remove else ""
        handed = [t for t in end["tasks"] if t["to"] != "close"]
        steps.append((f"tasks{sfx}", "ns", f"hand {len(handed)} open task(s) of {f} to the receiving factories' intake; "
                                         f"{len(end['tasks']) - len(handed)} close with the archive"))
        steps.append((f"requests{sfx}", "ns", f"withdraw {len(end['requests'])} open request(s) of {f}, citing this change"))
        if end["effects"]:
            steps.append((f"effects{sfx}", "orchestrator", "take over these pending checks, or hand each to its "
                          "receiving factory's lead: " + ", ".join(f"{e['effect']} ({e['effect_type']}) to {e['to']}"
                                                                  for e in end["effects"])))
        steps.append((f"announcements{sfx}", "ns", f"end {len(end['announcements'])} active announcement(s) of {f}"))
        if end["schedules"] and not remove:
            steps.append(("schedules-off", "orchestrator",
                          f"switch off these platform schedules: {', '.join(end['schedules'])}"))
        if end["tools"]:
            steps.append((f"tools{sfx}", "orchestrator",
                          f"remove the tool grants of {f} (connectors, sign-ins its threads hold): {', '.join(end['tools'])}"))
        steps.append((f"outside{sfx}", "ns", f"raise {len(end['outside'])} outside to-do(s) for the owner"))
        steps.append((f"docs{sfx}", "ns", "move the docs and checkpoints to archive with the factory folder, "
                                          "and handed-over docs in it to the project's context/"))
        given = [d for d in end["docs"] if d["action"] == "hand-over"]
        if given:
            steps.append((f"docs-hand-over{sfx}", "orchestrator", "tell each new owner which doc is theirs now: "
                          + ", ".join(f"{_handed_path(f, d['path'])} to {d['to']}" for d in given)))
        steps.append((f"agents{sfx}", "ns", f"end the agents of {f}: {', '.join(end['agents']) or 'none'}"))
        steps.append((f"report{sfx}", "ns", f"write factories/{f}/final-report.md"))
        steps.append((f"archive{sfx}", "ns", f"move factories/{f}/ to archive/{f}-<date>/"))
    if remove:
        if remove["schedules"]:
            steps.append(("schedules-off", "orchestrator",
                          f"switch off these platform schedules: {', '.join(remove['schedules'])}"))
        steps.append(("steward", "ns", f"end {', '.join(remove['agents']) or 'no steward'}"))
        steps.append(("undo-todos", "ns", f"raise {len(remove['todos'])} to-do(s) to undo setup steps outside"))
    steps.append(("files", "ns", "write nightshift.yaml without the ended factories"))
    steps.append(("status", "ns", "rebuild status/schedules.json, tools.json and waiting.json"))
    steps.append(("active", "ns", "mark the change active"))
    return steps


def _handed_path(factory: str, path: str) -> str:
    """Where a handed-over doc lives after the end: a doc in the factory's folder moves to the
    project's context/<factory>/, since the folder goes to archive; any other stays where it is."""
    inside = f"factories/{factory}/context/"
    return f"context/{factory}/{path[len(inside):]}" if path.startswith(inside) else path


def _block_for(fields: dict, do: str) -> tuple[str, dict | None]:
    name, _, factory = do.partition(":")
    blocks = end_blocks(fields)
    if factory:
        return name, next((b for b in blocks if b["factory"] == factory), None)
    return name, (blocks[0] if fields.get("end") else None)


def _source(cid: str) -> str:
    return f"file:changes/{cid}.md"


def _todo(ctx, topic: str, what: str, why: str):
    """Raise one owner to-do, once: a request with this topic is never written twice."""
    root = Path(ctx.root)
    for p in sorted((root / "requests").glob("*.md")) if (root / "requests").is_dir() else []:
        if records.read(p)[0].get("topic") == topic:
            return
    records.write_record(ctx, "request", {
        "short": what[:40], "kind": "todo", "factory": None, "topic": topic, "what": what, "why": why,
        "urgency": "whenever", "deadline": None, "safe_default": "left as it is", "blocks": [],
        "useful_until": (ctx.now + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")})


def _hand_task(ctx, cid: str, factory: str, task: dict):
    root = Path(ctx.root)
    inbox = eff.factory_dir(root, task["to"]) / "intake"
    for p in sorted(inbox.glob("*.md")) if inbox.is_dir() else []:
        f = records.read(p)[0]
        if f.get("from_factory") == factory and f.get("from_task") == task["task"]:
            return
    records.write_record(ctx, "intake", {
        "kind": "hand-off", "source": ledger.parse_source(_source(cid)), "trust": "trusted",
        "fields": {"task": task["task"], "why": f"factory {factory} ended (change {cid})"},
        "filed_by": ctx.role, "received_at": records.now_iso(ctx), "from_factory": factory,
        "from_task": task["task"]}, factory=task["to"])


def _withdraw_doc_edits(ctx, cid: str, factory: str, change_hash: str, closed: set):
    """Withdraw the factory's pending doc edits (learning T5): each one still open, or accepted and not yet
    applied, gets one ledger ``withdrawn`` citing this change, with the edit's id as its ``request``, and its
    ``state`` mirrors it as ``withdrawn``, so no report shows it and nothing applies it. Safe to repeat."""
    from . import lessons
    root = Path(ctx.root)
    for p in sorted((root / "lessons").glob("*/*.md")) if (root / "lessons").is_dir() else []:
        if p.parent.name == "inbox" or p.name.startswith("."):
            continue
        edit, _ = records.read(p)
        if edit.get("factory") != factory or edit.get("state") not in ("open", "accepted"):
            continue
        if edit.get("id") not in closed:
            ledger.append(ctx, "withdrawn", factory=factory, source=_source(cid), hash=change_hash,
                          fields={"request": edit["id"], "reason": f"factory {factory} ended (change {cid}): "
                                                                 f"doc edit {edit.get('number')} withdrawn"})
        lessons._mirror(p, {"state": "withdrawn"})


def end_step(ctx, do: str, cid: str, fields: dict, files: dict, step: dict):
    """One step of an end or a remove. Each is safe to repeat: it skips what is already done."""
    from . import announce, status
    root = Path(ctx.root)
    name, end = _block_for(fields, do)
    f = end["factory"] if end else None
    if name == "tasks":
        # A task marked close is closed through the task store's close operation, whatever the store:
        # its lead is ending, so the store lets the orchestrator close what this change marks close.
        # Once the folder is archived, a later step has run and the closes are done.
        store = None
        archived = not (Path(ctx.root) / "factories" / f).is_dir()
        for t in end["tasks"]:
            if t["to"] != "close":
                _hand_task(ctx, cid, f, t)
                continue
            if archived:
                continue
            store = store or _task_store(ctx, f)
            if store is not None:
                store.cli(["close", t["task"], "--factory", f, "--end-change", cid,
                           "--reason", f"factory {f} ended (change {cid})"], ctx)
    elif name == "requests":
        closed = {e.get("request") for e in ledger.events(root) if e.get("kind") in CLOSED_REQUEST}
        for r in end["requests"]:
            if r["request"] not in closed:
                ledger.append(ctx, "withdrawn", factory=f, source=_source(cid), hash=fields["hash"],
                              fields={"request": r["request"], "reason": f"factory {f} ended (change {cid})"})
        _withdraw_doc_edits(ctx, cid, f, fields["hash"], closed)
    elif name == "announcements":
        for aid in end["announcements"]:
            try:
                announce.end(ctx, aid, _source(cid))
            except Refused:
                pass  # already ended or expired
    elif name == "outside":
        for i, o in enumerate(end["outside"], 1):
            _todo(ctx, f"end:{f}:{i}", o["what"] + (f" ({o['ref']})" if o.get("ref") else ""),
                  f"factory {f} ended (change {cid}); nightshift can't do this outside step")
    elif name == "docs":
        dest = eff.factory_dir(root, f) / "ended-docs"
        for d in end["docs"]:
            src = root / d["path"]
            if d["action"] == "archive":
                to = None if d["path"].startswith(f"factories/{f}/") else dest / d["path"]
            else:
                to = root / _handed_path(f, d["path"])
            if to is not None and to != src and src.is_file():
                to.parent.mkdir(parents=True, exist_ok=True)
                os.replace(src, to)
    elif name == "agents":
        for role in end["agents"]:
            try:
                status.agents_end(ctx, role)
            except NotFound:
                pass
    elif name == "report":
        path = eff.factory_dir(root, f) / "final-report.md"
        if path.parent.is_dir() and not path.exists():  # once archived, the report went with the folder
            ids.write_new(path, f"# Final report: {f}\n\nEnded by change {cid} ({fields['command']}), "
                                f"{records.now_iso(ctx)}.\n\n{_end_summary(end)}.\n")
    elif name == "archive":
        src = eff.factory_dir(root, f)
        if src.is_dir():
            day = ctx.now.strftime("%Y-%m-%d")
            dest, n = root / "archive" / f"{f}-{day}", 1
            while dest.exists():
                n += 1
                dest = root / "archive" / f"{f}-{day}-{n}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(src, dest)
            step["path"] = records.rel(ctx, dest)
    elif name == "steward":
        for role in fields["remove"]["agents"]:
            try:
                status.agents_end(ctx, role, allow_named=True)
            except NotFound:
                pass
    elif name == "undo-todos":
        for t in fields["remove"]["todos"]:
            _todo(ctx, f"remove:{t['topic']}", t["undo"], f"nightshift was removed (change {cid})")
    elif name == "files":
        _apply_files(root, fields, files)
    elif name == "status":
        try:
            status.rebuild(ctx, only=["schedules", "tools", "waiting"])
        except CheckFailed as exc:
            raise CheckFailed(f"status rebuild after the change: {exc}") from None
    else:
        raise UsageError(f"unknown step {do!r}")


def removed(root) -> str | None:
    """The id of an applied /factory remove that no later init has undone, or None.

    While it holds, every schedule of the project stays off, the steward's too; a later
    /factory init starts over, as a resume ends a pause."""
    found = None
    for ev in ledger.events(Path(root), kind="change"):
        try:
            fields, _, _, _ = eff.read_change(root, ev.get("change"))
        except NotFound:
            continue
        if fields.get("remove"):
            found = ev.get("change")
        elif found and is_init(fields):
            found = None
    return found


# --------------------------------------------------------------------------
# Applying


def _approval(root: Path, fields: dict) -> str | None:
    """The approval event for this change's hash whose request is still open, or None."""
    closed = {e.get("request") for e in ledger.events(root) if e.get("kind") in CLOSED_REQUEST}
    for ev in reversed(ledger.events(root, kind="approval")):
        if ev.get("hash") == fields.get("hash") and ev.get("for") == "change" and ev.get("request") not in closed:
            return ev.get("id") or Path(ev["path"]).stem
    return None


def _validator_ok(root: Path, cid: str, fields: dict, files: dict):
    v = fields.get("validator")
    if not isinstance(v, dict) or "passed" not in v:
        raise Refused("no validator output in the change file: a validator thread runs "
                      f"config validate --all --change {cid} --write-into-change first")
    if not v.get("passed"):
        err = CheckFailed("the validator had findings; fix the proposal and propose it again")
        err.result = {"validator": v}
        raise err
    m = _CHECKED.search(str(v.get("output") or ""))
    from . import validate
    now = validate.validate(root, None, cid)
    if now["findings"]:
        err = CheckFailed("the validator finds problems now that it didn't before; run it again")
        err.result = {"findings": now["findings"]}
        raise err
    ok = {now["checked_hash"]}
    for f in _factories_in(files, fields):
        try:
            ok.add(eff.effective(root, f, cid)[1])  # a validator run with --factory
        except NotFound:
            pass
    if not m or m.group(1) not in ok:
        raise Refused("the validator checked a different version of this change; run it again")


def _apply_files(root: Path, fields: dict, files: dict):
    base = fields.get("base") or {}
    replaced = set()
    for name in _factories_in(files, fields):
        tdir = eff.factory_dir(root, name) / "type"
        if _type_files(files, name):
            want = {rel: text for rel, text in files.items() if rel.startswith(f"factories/{name}/type/")}
            done = tdir.is_dir() and all((root / r).is_file() and (root / r).read_text(encoding="utf-8") == t
                                         for r, t in want.items()) and len(
                [p for p in tdir.rglob("*") if p.is_file()]) == len(want)
            if not done:
                if _tree_hash(tdir) != base.get(f"factories/{name}/type/"):
                    raise Refused(f"factories/{name}/type/ changed since this change was proposed; propose it again")
                shutil.rmtree(tdir, ignore_errors=True)
            replaced.add(f"factories/{name}/type/")
    for rel, text in sorted(files.items()):
        path = root / rel
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            continue
        if not any(rel.startswith(t) for t in replaced):  # a replaced type was checked whole, above
            if _file_hash(path) != base.get(rel):
                raise Refused(f"{rel} changed since this change was proposed; propose it again")
        _write_text(path, text)


RULE_FILE = re.compile(r"^rules/(AR-[1-9][0-9]*)\.md$")


def _rule_events(ctx, cid: str, fields: dict, files: dict):
    """One ``rule`` event per rule file the change writes (docs/formats.md, "Approval rules"): ``added`` for a
    file that didn't exist when the change was proposed, else ``changed``; ``change`` is the change's id,
    the hash is the rule file as written, and the source is the change's own ledger event. A change that
    writes no rule writes none, and a rule already given an event for this change gets no second one."""
    root = Path(ctx.root)
    rules_in = sorted(m.group(1) for m in map(RULE_FILE.match, files) if m)
    if not rules_in:
        return
    change_ev = next((e for e in ledger.events(root, kind="change") if e.get("change") == cid), None)
    if change_ev is None:
        raise Refused(f"change {cid} has no change event in the ledger yet; its rule events cite it")
    done = {e.get("rule") for e in ledger.events(root, kind="rule") if e.get("change") == cid}
    base = fields.get("base") or {}
    for rule in rules_in:
        if rule in done:
            continue
        rel = f"rules/{rule}.md"
        action = "added" if base.get(rel) is None else "changed"
        ledger.append(ctx, "rule", factory=None, source={"kind": "ledger", "id": change_ev["id"]},
                      hash=hashing.digest(files[rel]),
                      fields={"rule": rule, "action": action, "change": cid, "short": f"{rule} {action}"})


INIT_MOVES = {"principles.md": "../principles.md"}  # the one move there is: init takes principles.md in


def _apply_moves(root: Path, fields: dict, cid: str):
    for rel, src in (fields.get("moves") or {}).items():
        if not is_init(fields) or INIT_MOVES.get(rel) != src:
            raise Refused(f"only init moves a file, and only {', '.join(INIT_MOVES.values())}: not {src}")
        old = (root / src).resolve()
        if old.is_file() and old != (root / rel).resolve():
            note = (f"Moved to nightshift/{rel} by /factory init (change {cid}). "
                    "Edit it there, through /factory.\n")
            _write_text(old, note)


def _ns_step(ctx, do: str, cid: str, fields: dict, files: dict, step: dict | None = None):
    root = Path(ctx.root)
    if end_blocks(fields) and do not in ("ledger", "active"):
        return end_step(ctx, do, cid, fields, files, step or {})
    if do == "ledger":
        if not any(e.get("change") == cid for e in ledger.events(root, kind="change")):
            factory = fields.get("factory")
            extra = {"change": cid}
            if fields.get("approval"):
                extra["approval"] = fields["approval"]
            try:
                ledger.policy_hash(root, factory)
            except NotFound:
                # A new factory, or init, has no rules in force yet: the event carries the change's own hash.
                extra["policy_hash"] = fields["hash"]
            rel = records.rel(ctx, eff.find_change(root, cid))
            ledger.append(ctx, "change", factory=factory, source=f"file:{rel}", hash=fields["hash"],
                          fields=extra, body=eff.files_to_body(files) if files else "")
    elif do == "files":
        _apply_files(root, fields, files)
        _rule_events(ctx, cid, fields, files)
    elif do == "moves":
        _apply_moves(root, fields, cid)
    elif do == "policy":
        from . import policy
        for name in _factories_in(files, fields):
            policy.render(ctx, name)
    elif do == "status":
        from . import status
        try:
            status.rebuild(ctx, only=["schedules", "tools"])
        except CheckFailed as exc:
            raise CheckFailed(f"status rebuild after the change: {exc}") from None
    elif do == "active":
        pass  # the status is set by the caller
    else:
        raise UsageError(f"unknown step {do!r}")


def _agents_check(root: Path, fields: dict, files: dict, change: str | None = None) -> list[str]:
    """Standing roles the change needs that agents.json doesn't hold yet, each factory's leads for that
    factory: another factory's agent of the same name is never taken for it, or taken over by it. With ``change``,
    that change's files count as written."""
    have = {a.get("role"): a.get("factory") for a in records.load_agents(root)}
    left = []
    if is_init(fields):
        left += [r for r in ("orchestrator", "steward") if r not in have]
    for name in _factories_in(files, fields):
        rules = _rules(root, name, change) or {}
        for r, a in (rules.get("agents") or {}).items():
            if not isinstance(a, dict) or a.get("kind") != "lead" or have.get(r) == name:
                continue
            if have.get(r):
                raise Refused(f"factory {name}'s lead {r} has the name of an agent of factory {have[r]}; "
                              "give the lead its own name in a new change")
            left.append(r)
    return left


def _todos_check(ctx, fields: dict, files: dict) -> list[str]:
    from . import setup_todos
    missing = []
    for scope in [fields.get("factory")]:  # init raises the project's, /factory new the factory's
        for t in setup_todos.todos(ctx, scope)["todos"]:
            if not t["done"] and not t.get("request"):
                missing.append(t["topic"])
    return missing


def apply(ctx, cid: str, did: str | None = None) -> dict:
    """Run the checklist from the first step not done. Result: applied, steps, waiting_on."""
    _orchestrator(ctx)
    root = Path(ctx.root)
    fields, body, files, path = _load(root, cid)
    if fields.get("status") in ("rolled-back", "rejected", "expired"):
        raise Refused(f"change {cid} is {fields['status']}")
    if change_hash(fields, files) != fields.get("hash"):
        raise Refused(f"change {cid} was edited after it was proposed (hash differs); propose it again")
    started = any(e.get("change") == cid for e in ledger.events(root, kind="change"))
    if not started:
        # Nothing is applied yet: check everything again, whatever the file's status and class say
        # (neither is in the change's hash, so neither is trusted).
        for rel, want in (fields.get("base") or {}).items():
            now = _tree_hash(root / rel) if rel.endswith("/") else _file_hash(root / rel)
            if now != want:
                raise Refused(f"{rel} changed since this change was proposed; propose it again")
        # Like the class, schedules_on isn't trusted from the file: a change applied without a card has
        # no approval holding its hash. Worked out again from the files and the nightshift.yaml the base
        # check just confirmed, it must match, so an honest change always does.
        plain = not (end_blocks(fields) or fields.get("pause") or fields.get("resume"))
        want = schedules_switched_on(root, fields, files) if plain else None
        have = fields.get("schedules_on")
        if (list(have or []) != want) if plain else have is not None:
            raise Refused(f"change {cid} says it switches on {have or 'no'} schedule(s), but its files switch on "
                          f"{want or 'none'}; propose it again")
        _validator_ok(root, cid, fields, files)
        if plain:
            _agents_check(root, fields, files, cid)  # a lead's name another factory uses stops it before any write
        from . import classify
        cls = classify.classify(root, cid)
        fields["class"], fields["class_rule"] = cls["class"], cls["class_rule"]
        if cls["class"] == "loosen":
            approval = _approval(root, fields)
            if not approval:
                raise Refused(f"change {cid} is a loosening: it needs the owner's approval of hash "
                              f"{hashing.short(fields['hash'])} ({fields['hash']}) first")
            fields["approval"] = approval
        mine = set(_factories_in(files, fields)) or {None}
        for oid, ofields, ofiles, _ in _open_changes(root):
            theirs = set(_factories_in(ofiles, ofields)) or {None}
            if oid != cid and mine & theirs:
                raise Refused(f"change {oid} is still being applied; finish it first (change resume)")
        fields["status"] = "approved"
        _save(path, fields, body)
    steps = fields.get("steps") or []
    if did is not None:
        step = next((s for s in steps if s.get("do") == did), None)
        if step is None:
            raise UsageError(f"change {cid} has no step {did!r}")
        if step.get("by") != "orchestrator":
            raise UsageError(f"step {did} is run by ns.py, not confirmed by hand")
        first = next((s for s in steps if not s.get("done_at")), None)
        if step.get("done_at") is None and first is not step:
            raise Refused(f"step {did} comes after {first.get('do')}, which isn't done")
    waiting = None
    for step in steps:
        if step.get("done_at"):
            continue
        do = step.get("do")
        if step.get("by") == "orchestrator":
            left = []
            if do == "agents":
                left = _agents_check(root, fields, files)
            elif do == "todos":
                left = _todos_check(ctx, fields, files)
            elif did != do:
                left = [step["step"]]
            if left:
                waiting = {"step": do, "do": step["step"], "left": left}
                break
        else:
            if fields["status"] == "approved":
                fields["status"] = "applying"
                _save(path, fields, body)
            _ns_step(ctx, do, cid, fields, files, step)
            if do == "active":
                fields["status"] = "active"
        step["done_at"] = records.now_iso(ctx)
        if fields["status"] == "approved":
            fields["status"] = "applying"
        _save(path, fields, body)
    applied = all(s.get("done_at") for s in steps)
    out = {"id": cid, "applied": applied, "status": fields["status"],
           "steps": [{"do": s.get("do"), "by": s.get("by"), "done_at": s.get("done_at")} for s in steps]}
    if waiting:
        out["waiting_on"] = waiting
    return out


def _open_changes(root: Path):
    paths = sorted(Path(root).glob("changes/*.md")) + sorted(Path(root).glob("factories/*/changes/*.md"))
    for p in paths:
        try:
            fields, body = records.read(p)
        except CheckFailed:
            continue
        if fields.get("status") in ("approved", "applying") or (
                fields.get("status") == "active" and not all(s.get("done_at") for s in fields.get("steps") or [])):
            yield p.stem, fields, eff.files_from_body(body), p


def resume(ctx) -> dict:
    """Finish every half-applied change from its last recorded step. Run on every wake."""
    _orchestrator(ctx)
    root = Path(ctx.root)
    done, waiting = [], []
    for cid, fields, _, _ in sorted(_open_changes(root), key=lambda x: x[1].get("written_at") or ""):
        out = apply(ctx, cid)
        (waiting if out.get("waiting_on") else done).append(
            {"id": cid, **({"waiting_on": out["waiting_on"]} if out.get("waiting_on") else {})})
    return {"resumed": [d["id"] for d in done], "waiting": waiting, "paused": paused(root)}


# --------------------------------------------------------------------------
# Command line: init, type copy, change propose | apply | resume


def _take_from(argv):
    from_path = eff.take(argv, "--from")
    sets = []
    while "--set" in argv:
        sets.append(eff.take(argv, "--set"))
    return records.load_input(from_path, sets) if (from_path or sets) else ({}, "")


def cli(argv: list[str], ctx) -> dict:
    command = (getattr(ctx, "command", "") or "").split(" ")[0]
    argv = list(argv)
    if command == "init":
        fields, body = _take_from(argv)
        eff.no_more(argv)
        if not body:
            raise UsageError("usage: init --from FILE (nightshift.yaml as a fenced block in the body)")
        _orchestrator(ctx)
        return init(ctx, fields, body)
    if command == "type":
        if argv[:1] != ["copy"] or len(argv) < 2:
            raise UsageError("usage: type copy <factory> --type DIR")
        factory, argv = argv[1], argv[2:]
        type_dir = eff.take(argv, "--type")
        eff.no_more(argv)
        if not type_dir:
            raise UsageError("type copy needs --type DIR")
        _orchestrator(ctx)
        out = type_copy(ctx, factory, type_dir)
        return {"lock_hash": out["lock_hash"], "files": sorted(out["files"]),
                "body": eff.files_to_body(out["files"])}
    if command == "change":
        if not argv:
            raise UsageError("change needs a subcommand: propose, apply, resume")
        sub, argv = argv[0], argv[1:]
        if sub == "propose":
            factory = eff.take(argv, "--factory")
            project = eff.take(argv, "--project", has_value=False)
            if bool(factory) == bool(project):
                raise UsageError("change propose needs exactly one of --factory NAME and --project")
            fields, body = _take_from(argv)
            eff.no_more(argv)
            return propose(ctx, factory, fields, body)
        if sub == "apply":
            if not argv:
                raise UsageError("usage: change apply <change-id> [--did STEP]")
            cid, argv = argv[0], argv[1:]
            did = eff.take(argv, "--did")
            eff.no_more(argv)
            records.check_id(cid, "change id")
            return apply(ctx, cid, did)
        if sub == "resume":
            eff.no_more(argv)
            return resume(ctx)
        raise UsageError(f"unknown change subcommand {sub!r}")
    raise UsageError(f"apply.py doesn't run {command!r}")
