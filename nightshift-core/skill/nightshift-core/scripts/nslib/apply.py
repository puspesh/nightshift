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
covers, so a resume turns back on what the pause turned off).

The change's ``hash`` is the one digest over its factory, command, files,
moves and pause or resume record. The card shows it; ``change apply``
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
from pathlib import Path

from . import CheckFailed, NotFound, Refused, UsageError, hashing, ids, ledger, records
from . import effective as eff

PROJECT = None  # the factory value of a project-level change
OPEN = ("proposed", "approved", "applying")
CLOSED_REQUEST = ("withdrawn", "expired")

_PAUSE = re.compile(r"^/factory\s+([a-z][a-z0-9_-]*)\s+pause\s*$")
_RESUME = re.compile(r"^/factory\s+([a-z][a-z0-9_-]*)\s+resume\s*$")
_INIT = re.compile(r"^/factory\s+init\s*$")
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
    return hashing.digest(_canon({
        "factory": fields.get("factory"),
        "command": fields.get("command"),
        "files": files,
        "moves": fields.get("moves") or {},
        "pause": fields.get("pause"),
        "resume": fields.get("resume"),
    }))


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
    if "nightshift.yaml" in files:
        before = eff.read_yaml_if(root / "nightshift.yaml") or {}
        after = eff.parse_yaml(files["nightshift.yaml"]) or {}
        lines += _diff_lines(before, after, "nightshift")
    for name in _factories_in(files, fields):
        if not files and not fields.get("pause") and not fields.get("resume"):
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
    if not lines:
        lines = ["(no change to the effective rules)"]
    if len(lines) > DIFF_MAX:
        lines = lines[:DIFF_MAX] + [f"... and {len(lines) - DIFF_MAX} more lines; the files are in the body"]
    return "\n".join(lines)


def _schedule_keys(rules: dict | None, project: bool) -> list[str]:
    if not rules:
        return []
    if project:
        return [f"steward {rules.get('steward')}"] if rules.get("steward") else []
    return sorted(_canon(t) for t in rules.get("triggers") or [] if t.get("kind") == "schedule")


def plan_steps(root: Path, cid: str, fields: dict, files: dict) -> list[dict]:
    """The apply checklist for this change. ``by`` is ns (this script) or orchestrator."""
    names = _factories_in(files, fields)
    new = _new_factories(root, names) if files else []
    init = is_init(fields)
    steps = [("ledger", "ns", "ledger event with the approved files")]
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
    files = eff.files_from_body(body)
    _check_paths(files, factory)
    cid = ids.new_id(ctx.role, now=ctx.now)
    data = {"short": fields.get("short") or command[:40], "factory": factory, "command": command,
            "requested_by": fields.get("requested_by") or ctx.role}

    m_pause, m_resume = _PAUSE.match(command), _RESUME.match(command)
    if m_pause:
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
    data["base"] = _base(root, files, factory)
    data["hash"] = change_hash(data, files)
    data.update({"diff": "(computed below)", "class": "loosen", "class_rule": "unlisted", "status": "proposed",
                 "steps": []})
    stamped = records.stamp(data, ctx, cid)
    path = (eff.factory_dir(root, factory) if factory else root) / "changes" / f"{cid}.md"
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


def init(ctx, fields: dict, body: str) -> dict:
    """Create nightshift/ with its folders and empty status files, and propose the init change."""
    root = Path(ctx.root)
    if root.exists():
        raise Refused(f"{root.name}/ already exists: nightshift is set up here")
    files = eff.files_from_body(body)
    if "nightshift.yaml" not in files:
        raise UsageError("init needs nightshift.yaml in the body, as a fenced block with path=nightshift.yaml")
    extra = sorted(set(files) - {"nightshift.yaml", "principles.md"})
    if extra:
        raise UsageError(f"init carries only nightshift.yaml and principles.md, not {', '.join(extra)}")
    moves = {}
    old = root.parent / "principles.md"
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
        records.write_json_if_changed(root / "status" / f"{name}.json", data, ctx)
        created.append(f"status/{name}.json")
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


def _ns_step(ctx, do: str, cid: str, fields: dict, files: dict):
    root = Path(ctx.root)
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


def _agents_check(root: Path, fields: dict, files: dict) -> list[str]:
    """Standing roles the change needs that agents.json doesn't hold yet."""
    have = {a.get("role") for a in records.load_agents(root)}
    need = []
    if is_init(fields):
        need += ["orchestrator", "steward"]
    for name in _factories_in(files, fields):
        rules = _rules(root, name) or {}
        need += [r for r, a in (rules.get("agents") or {}).items()
                 if isinstance(a, dict) and a.get("kind") == "lead"]
    return [r for r in need if r not in have]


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
        _validator_ok(root, cid, fields, files)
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
            _ns_step(ctx, do, cid, fields, files)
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
