"""Plans approved on a card: plan freeze and plan check (docs/cli.md, "plan").

A plan whose home is project files lives in ``factories/<factory>/plans/<slug>/``,
where its lead drafts design.md, work-plan.md and decisions.md. Before asking
for approval the lead freezes it: ``plan freeze`` copies the three files into
``v<N>/`` (N is the plan's ``version``), which is never written again, and
prints the hashes of ``v<N>/design.md`` and ``v<N>/work-plan.md`` for the
request's ``hashes``. decisions.md is copied for the record but not hashed, so
decisions logged while the card waits don't void it.

When the owner answers the card, the orchestrator runs ``plan check`` before
it writes the approval: it hashes the frozen files again and compares them
with the request. A changed file voids the approval (exit 1, naming it).

``card_plan_gate`` is what ``tasks from-plan`` asks before it creates tasks
(decision D2), whichever task store adapter runs it: a plan in the factory's
plans folder starts only from its frozen copy, and only with an owner's
approval of its hashes when it needs one.

The task table is checked with the parser ``tasks from-plan`` uses (the
``from_plan.py`` beside the factory's task store adapter), so a table that
from-plan would refuse fails here, before the card is sent.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import CheckFailed, NotEnabled, NotFound, Refused, UsageError, adapters, hashing, records

FILES = ("design.md", "work-plan.md", "decisions.md")
ENVELOPE_HEADER = ["threads_at_once", "threads_in_total", "review_rounds", "deadline"]
DURATION = re.compile(r"^([0-9]+)(m|h|d)$")
MINUTES = {"m": 1, "h": 60, "d": 24 * 60}
SIZES = ("S", "M", "L")
HASHED = {"design.md": "design", "work-plan.md": "work-plan"}  # file -> its name in the request's hashes
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


# --------------------------------------------------------------------------
# Paths

def plan_dir(root, factory: str, slug: str) -> Path:
    records.check_name(factory, "factory")
    if not isinstance(slug, str) or not SLUG.match(slug):
        raise UsageError(f"bad slug {slug!r}: lowercase letters, digits and single hyphens")
    return Path(root) / "factories" / factory / "plans" / slug


def frozen_dir(root, factory: str, slug: str, version: int) -> Path:
    if not isinstance(version, int) or version < 1:
        raise UsageError("a plan version starts at 1")
    return plan_dir(root, factory, slug) / f"v{version}"


def file_hashes(folder: Path) -> list[dict]:
    """The request's ``hashes`` for a frozen folder: one entry per hashed file, in FILES order."""
    out = []
    for name, key in HASHED.items():
        p = folder / name
        if not p.is_file():
            raise NotFound(f"no {name} in {folder.name}/")
        out.append({"effect": key, "hash": hashing.digest_file(p)})
    return out


# --------------------------------------------------------------------------
# The task table, through from-plan's own parser

def _from_plan(ctx, factory):
    """(from_plan module, task store adapter module) for the factory's task store."""
    _, folder, _, module = adapters.resolve(ctx, "task_store", factory)
    path = Path(folder) / "from_plan.py"
    if not path.is_file():
        raise NotEnabled("the task store adapter has no from_plan.py, so the task table can't be checked")
    spec = importlib.util.spec_from_file_location("ns_task_store_from_plan", path)
    fp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fp)
    return fp, module


def check_table(ctx, factory: str, area, text: str) -> None:
    """Refuse (exit 1, with findings) a task table that ``tasks from-plan`` would refuse."""
    fp, store = _from_plan(ctx, factory)
    from .validate import glob_within, globs_overlap
    kinds = getattr(store, "type_task_kinds", lambda root, f: [])(ctx.root, factory)
    scope, provides = getattr(store, "plan_limits", lambda root, f, a: (None, None))(ctx.root, factory, area)
    try:
        rows = fp.read_table(text)
    except UsageError as exc:
        err = CheckFailed(f"work-plan.md: {exc}")
        err.result = {"findings": [{"row": None, "problem": str(exc)}]}
        raise err from None
    findings = fp.check_table(rows, globs_overlap, fp.KINDS + tuple(kinds), list(scope or {}))
    if provides is not None:
        findings += fp.check_limits(rows, scope, provides, glob_within)
    if findings:
        err = CheckFailed(f"{len(findings)} problem(s) in the task table; nothing frozen")
        err.result = {"findings": findings}
        raise err


# --------------------------------------------------------------------------
# plan freeze

def _version(fields: dict, name: str) -> int:
    v = fields.get("version")
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise CheckFailed(f"{name} has no version (a whole number from 1) in its front matter")
    return v


def _lead_of(ctx, factory, lead_number) -> dict:
    agent = records.find_agent(ctx.root, ctx.role) if ctx.role else None
    if not agent or agent.get("kind") != "lead" or agent.get("factory") != factory:
        raise Refused(f"only a lead of factory {factory!r} (in status/agents.json) freezes its plans")
    records.check_lead_number(ctx, lead_number)
    return agent


def freeze(ctx, factory: str, slug: str, lead_number) -> dict:
    draft = plan_dir(ctx.root, factory, slug)
    agent = _lead_of(ctx, factory, lead_number)
    for name in FILES:
        if not (draft / name).is_file():
            raise NotFound(f"no {name} in factories/{factory}/plans/{slug}/")
    design, _ = records.read(draft / "design.md")
    work, _ = records.read(draft / "work-plan.md")
    version = _version(design, "design.md")
    if _version(work, "work-plan.md") != version:
        raise CheckFailed(f"design.md says version {version}, work-plan.md says {work.get('version')}")
    for name, fields in (("design.md", design), ("work-plan.md", work)):
        if fields.get("plan") not in (None, slug):
            raise CheckFailed(f"{name} names plan {fields.get('plan')!r}, not {slug!r}")
    if design.get("factory") not in (None, factory):
        raise CheckFailed(f"design.md names factory {design.get('factory')!r}, not {factory!r}")
    if design.get("lead") not in (None, ctx.role):
        raise Refused(f"design.md names lead {design.get('lead')!r}; only that lead freezes it")
    target = draft / f"v{version}"
    if target.exists():
        raise Refused(f"v{version}/ exists already: a frozen version is never rewritten; raise the version")

    check_table(ctx, factory, agent.get("area"), (draft / "work-plan.md").read_text(encoding="utf-8"))

    # Copy into a temporary folder beside the target, then rename it: v<N>/ appears whole or not at all.
    tmp = Path(tempfile.mkdtemp(prefix=f".v{version}-", dir=draft))
    try:
        for name in FILES:
            shutil.copyfile(draft / name, tmp / name)
        if target.exists():  # someone froze it meanwhile
            raise Refused(f"v{version}/ exists already: a frozen version is never rewritten")
        os.rename(tmp, target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return {"path": records.rel(ctx, target), "version": version, "plan": f"{slug}/v{version}",
            "files": list(FILES), "hashes": file_hashes(target)}


# --------------------------------------------------------------------------
# plan check

def check(ctx, factory: str, slug: str, version: int, request: str) -> dict:
    folder = frozen_dir(ctx.root, factory, slug, version)
    records.check_id(request, "request id")
    req_path = Path(ctx.root) / "requests" / f"{request}.md"
    if not req_path.is_file():
        raise NotFound(f"no request {request}")
    req, _ = records.read(req_path)
    if req.get("for") != "plan":
        raise Refused(f"request {request} is not for a plan (for: {req.get('for')!r})")
    if req.get("factory") not in (None, factory):
        raise Refused(f"request {request} is for factory {req.get('factory')!r}, not {factory!r}")
    if req.get("plan") not in (None, f"{slug}/v{version}"):
        raise Refused(f"request {request} is for plan {req.get('plan')!r}, not {slug}/v{version}")
    if not folder.is_dir():
        raise NotFound(f"no frozen v{version}/ for plan {slug} in factory {factory}")

    asked = {}
    for h in req.get("hashes") or []:
        if isinstance(h, dict) and h.get("effect") in HASHED.values():
            asked[h["effect"]] = h.get("hash")
    now = file_hashes(folder)
    changed = []
    for entry, name in zip(now, HASHED):
        want = asked.get(entry["effect"])
        if want is None:
            changed.append({"file": name, "problem": "the request has no hash for it"})
        elif want != entry["hash"]:
            changed.append({"file": name, "problem": "changed since the request", "asked": want,
                            "now": entry["hash"]})
    if changed:
        err = CheckFailed(f"{', '.join(c['file'] for c in changed)} in v{version}/ doesn't match "
                          f"request {request}: the approval is void; ask again with fresh hashes")
        err.result = {"matches": False, "changed": changed, "hashes": now}
        raise err
    return {"matches": True, "plan": f"{slug}/v{version}", "request": request, "hashes": now}


# --------------------------------------------------------------------------
# What tasks from-plan asks first (decision D2)

def _minutes(value) -> int | None:
    m = DURATION.match(str(value or "").strip())
    return int(m.group(1)) * MINUTES[m.group(2)] if m else None


def _cells(line: str) -> list[str]:
    """A markdown table row's cells: one leading and one trailing pipe are the row's edges."""
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


TASK_HEADER = ["id", "title", "kind", "touches", "depends", "checks", "size"]  # docs/plan-tasks.md


def read_task_table(text: str) -> list[dict] | None:
    """The rows of a work plan's task table: the table under the ``## Tasks`` heading whose header is
    exactly TASK_HEADER (docs/plan-tasks.md); other tables are ignored. Each row is a dict by column,
    with ``_extra`` for cells past the last column. None if there is no such table.

    The one reader of the task table: the card plan gate reads sizes with it and every task store's
    ``tasks from-plan`` reads its tasks with it, so both always see the same table."""
    lines = text.replace("\r\n", "\n").split("\n")
    in_tasks = False
    for i, line in enumerate(lines):
        if re.match(r"^##\s", line):
            in_tasks = line.strip() == "## Tasks"
            continue
        if in_tasks and line.strip().startswith("|") and _cells(line) == TASK_HEADER:
            rows = []
            for row in lines[i + 2:]:  # skip the |---| line
                if not row.strip().startswith("|"):
                    break
                cells = _cells(row)
                cells += [""] * (len(TASK_HEADER) - len(cells))
                rows.append(dict(zip(TASK_HEADER, cells[:len(TASK_HEADER)])) | {"_extra": cells[len(TASK_HEADER):]})
            return rows
    return None


def read_envelope(text: str) -> dict | None:
    """The plan's own envelope: the first row under ``## Envelope``, or None if there is none."""
    lines = text.replace("\r\n", "\n").split("\n")
    inside = False
    for i, line in enumerate(lines):
        if re.match(r"^##\s", line):
            inside = line.strip() == "## Envelope"
            continue
        if inside and line.strip().startswith("|") and _cells(line) == ENVELOPE_HEADER:
            if i + 2 < len(lines) and lines[i + 2].strip().startswith("|"):
                return dict(zip(ENVELOPE_HEADER, _cells(lines[i + 2]) + [""] * len(ENVELOPE_HEADER)))
            return None
    return None


def beyond_envelope(plan_env: dict | None, rows: list[dict], factory_env: dict) -> list[str]:
    """What in the plan goes beyond the factory's envelope. A missing table or an unreadable cell
    counts as beyond: a plan that doesn't show it fits asks the owner."""
    out = []
    sizes = [(r.get("id"), str(r.get("size") or "").strip()) for r in rows]
    # A cell that isn't exactly S, M or L shows no size, so it can't show it fits (D3 of
    # core-follow-ups-4): it asks the owner whether or not the factory sets largest_plan.
    out += [f"task {tid} has size {cell!r}, which isn't S, M or L" for tid, cell in sizes if cell not in SIZES]
    largest = factory_env.get("largest_plan")
    if largest in SIZES:
        over = sorted({cell for _, cell in sizes if cell in SIZES and SIZES.index(cell) > SIZES.index(largest)})
        if over:
            out.append(f"a task of size {', '.join(over)} is over the factory's largest_plan {largest}")
    if plan_env is None:
        return out + ["the plan has no envelope table"]
    for mine, theirs in (("threads_at_once", "threads_at_once"), ("threads_in_total", "threads_per_day"),
                         ("review_rounds", "review_rounds")):
        cell = plan_env.get(mine, "").strip()
        if not cell.isdigit():
            out.append(f"envelope {mine} {cell!r} isn't a whole number")
        elif isinstance(factory_env.get(theirs), int) and int(cell) > factory_env[theirs]:
            out.append(f"envelope {mine} {cell} is over the factory's {theirs} {factory_env[theirs]}")
    plan_mins = _minutes(plan_env.get("deadline"))
    if plan_mins is None:
        out.append(f"envelope deadline {plan_env.get('deadline', '')!r} isn't a duration (30m, 4h, 7d)")
    elif _minutes(factory_env.get("deadline")) is not None and plan_mins > _minutes(factory_env["deadline"]):
        out.append(f"envelope deadline {plan_env['deadline']} is over the factory's {factory_env['deadline']}")
    return out


def _by_name(entries) -> dict:
    return {h.get("effect"): h.get("hash") for h in entries or [] if isinstance(h, dict)}


def _root_of(path: Path, factory: str) -> Path | None:
    """The nightshift root above ``factories/<factory>/plans/`` in a plan path, or None."""
    parts = path.resolve().parts
    for i in range(len(parts) - 2):
        if parts[i:i + 3] == ("factories", factory, "plans"):
            return Path(*parts[:i])
    return None


def card_plan_gate(root, factory: str, path, slug: str, version: int, rows: list[dict] | None) -> dict | None:
    """Refuse a plan in the factory's own plans folder (a plan approved on a card) that may not start.

    Every task store's ``tasks from-plan`` calls this before it creates anything. ``root`` is the
    nightshift root, or None to find it from the path. Returns None when the plan file isn't in
    ``factories/<factory>/plans/`` (a plan approved by merge). Otherwise the plan must be the frozen
    ``<slug>/v<version>/work-plan.md``, and it needs an owner's approval event whose hashes match the
    frozen files when (D2) the factory's effective mode isn't ``automatic``, the plan goes beyond the
    factory's envelope, or a ``for: plan`` request names this plan version, or ``rows`` is None (no
    task table under ``## Tasks``, so the sizes can't be read). Result: ``approval_needed``
    (the reasons, [] when it may start without approval) and ``approval`` (the event's id, or None).
    """
    from . import effective, ledger

    path = Path(path)
    records.check_name(factory, "factory")
    root = Path(root) if root is not None else _root_of(path, factory)
    if root is None:
        return None
    try:
        rel = path.resolve().relative_to((root / "factories" / factory / "plans").resolve())
    except ValueError:
        return None
    if rel.parts != (slug, f"v{version}", "work-plan.md"):
        raise Refused(f"a plan in the factory's plans folder starts only from its frozen copy, "
                      f"{slug}/v{version}/work-plan.md (plan freeze), not {rel.as_posix()}")
    now = _by_name(file_hashes(path.parent))

    try:
        rules, _ = effective.effective(root, factory)
    except NotFound:
        rules = {}
    reasons = []
    if rules.get("mode") != "automatic":
        reasons.append(f"the factory's mode is {rules.get('mode') or 'unset'}, not automatic")
    envelope = rules.get("envelope") if isinstance(rules.get("envelope"), dict) else {}
    if rows is None:  # no task table under ## Tasks: its sizes can't be read, so the owner decides
        reasons.append("the plan has no task table under '## Tasks', so its sizes can't be read")
    reasons += beyond_envelope(read_envelope(path.read_text(encoding="utf-8")), rows or [], envelope)
    plan_ref = f"{slug}/v{version}"
    req_dir = root / "requests"
    for req in sorted(req_dir.glob("*.md")) if req_dir.is_dir() else []:
        fields, _ = records.read(req)
        if fields.get("for") != "plan" or fields.get("factory") not in (None, factory):
            continue
        if fields.get("plan") == plan_ref or (fields.get("plan") is None and _by_name(fields.get("hashes")) == now):
            reasons.append(f"request {fields.get('id')} asks the owner to approve {plan_ref}")
            break
    if not reasons:
        return {"approval_needed": [], "approval": None}

    for ev in reversed(ledger.events(root, kind="approval", factory=factory)):
        if ev.get("for") == "plan" and (ev.get("approved_by") == "owner" or _rule_in_force(root, ev)):
            got = _by_name(ev.get("hashes"))
            if all(got.get(k) == h for k, h in now.items()):
                return {"approval_needed": reasons, "approval": ev.get("id")}
    err = Refused(f"{plan_ref} needs the owner's approval ({'; '.join(reasons)}), and no approval event "
                  f"matches the hashes of its frozen files; nothing created")
    err.result = {"approval_needed": reasons, "hashes": [{"effect": k, "hash": h} for k, h in now.items()]}
    raise err


def _rule_in_force(root: Path, approval: dict) -> bool:
    """An approval under a rule (``approved_by: AR-n``) counts when that rule was active at the approval's
    time: added or changed before it, with no ``suspended`` or ``revoked`` event before it, and the
    approval not past the rule's ``expires``."""
    from datetime import date
    from . import ledger
    from .rules import RULE_ID, rule_path
    by = str(approval.get("approved_by") or "")
    if not RULE_ID.match(by):
        return False
    try:
        at = records.parse_time(approval["written_at"])
        expires = date.fromisoformat(str(records.read(rule_path(root, by))[0].get("expires")))
    except Exception:
        return False  # fails closed: an unreadable time, rule or expiry approves nothing
    state = None
    for ev in ledger.events(root, kind="rule"):
        if ev.get("rule") != by:
            continue
        if ev.get("id") == approval.get("id") or records.parse_time(ev["written_at"]) > at:
            break
        state = ev.get("action")
    return state in ("added", "changed") and at.date() <= expires


# --------------------------------------------------------------------------
# plan graph

PLACE = re.compile(r"^([a-z0-9][a-z0-9_.-]*):(.+)$")
GRAPH_NOTE = "<!-- Written by `ns.py plan graph` from the Tasks table. Don't edit it by hand: change the table and run it again. -->"


def _entries(cell: str) -> list[str]:
    return [e.strip() for e in str(cell or "").split(";") if e.strip()]


def _touch(entry: str) -> tuple[str | None, str]:
    """(place, path) for a touches entry: ``<place>:<path>``, or a bare path (place None, any place)."""
    m = PLACE.match(entry)
    return (m.group(1), m.group(2)) if m else (None, entry)


def _share(a: dict, b: dict) -> bool:
    from .validate import globs_overlap
    for x in _entries(a["touches"]):
        for y in _entries(b["touches"]):
            (px, tx), (py, ty) = _touch(x), _touch(y)
            if (px is None or py is None or px == py) and globs_overlap(tx, ty):
                return True
    return False


def runner(row: dict) -> str:
    """Who runs a task (roles/lead.md, "Getting workers and reviewers"): size S a lead's subagent,
    larger a worker thread of its own."""
    return "subagent" if row["size"] == "S" else "worker"


def waves(rows: list[dict]) -> list[list[dict]]:
    """Tasks in waves: each after the waves of its depends in this plan, and never in a wave with a
    task that touches the same path. Table order decides between tasks free to go in the same place."""
    ids = [r["id"] for r in rows]
    if len(set(ids)) != len(ids) or not all(ids):
        raise CheckFailed("the task table has a missing or repeated id")
    by_id = {r["id"]: r for r in rows}
    deps = {r["id"]: [d for d in _entries(r["depends"]) if d in by_id] for r in rows}
    wave_of: dict[str, int] = {}
    placed: list[list[dict]] = []
    left = list(rows)
    while left:
        ready = [r for r in left if all(d in wave_of for d in deps[r["id"]])]
        if not ready:
            raise CheckFailed("the task table's depends form a loop: " + ", ".join(r["id"] for r in left))
        for r in ready:
            n = max([wave_of[d] + 1 for d in deps[r["id"]]], default=0)
            while n < len(placed) and any(_share(r, o) for o in placed[n]):
                n += 1
            if n == len(placed):
                placed.append([])
            placed[n].append(r)
            wave_of[r["id"]] = n
        left = [r for r in left if r["id"] not in wave_of]
    return placed


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def graph_lines(rows: list[dict]) -> list[str]:
    """The Graph section's lines: one per wave, then the integration line after a parallel build wave."""
    by_id = {r["id"] for r in rows}
    out = []
    planned = waves(rows)
    for i, wave in enumerate(planned, 1):
        tasks = []
        for r in wave:
            outside = [d for d in _entries(r["depends"]) if d not in by_id]
            tasks.append(f"{r['id']} ({r['size']}, {runner(r)}" + (f"; after {', '.join(outside)})" if outside else ")"))
        head = f"- Wave {i}, in parallel: " if len(wave) > 1 else f"- Wave {i}: "
        out.append(head + _join(tasks) + ".")
        built = [r["id"] for r in wave if r["kind"] == "build"]
        if len(built) > 1:
            then = f"before wave {i + 1}" if i < len(planned) else "before the plan closes"
            out.append(f"- Integration after wave {i}: {_join(built)} merged together and reviewed as a whole, {then}.")
    return out


def graph_section(rows: list[dict]) -> str:
    return "## Graph\n\n" + GRAPH_NOTE + "\n\n" + "\n".join(graph_lines(rows)) + "\n"


def _merged(path: Path, base: str) -> bool:
    """Is the file on the base branch already (a plan approved by merging)?"""
    folder = path.resolve().parent
    top = subprocess.run(["git", "-C", str(folder), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True)
    if top.returncode != 0:
        raise UsageError(f"--base {base}: {path} isn't in a git checkout")
    rel = path.resolve().relative_to(Path(top.stdout.strip()).resolve()).as_posix()
    ok = subprocess.run(["git", "-C", top.stdout.strip(), "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"],
                        capture_output=True, text=True)
    if ok.returncode != 0:
        raise UsageError(f"--base {base} isn't a commit in that checkout")
    return subprocess.run(["git", "-C", top.stdout.strip(), "cat-file", "-e", f"{base}:{rel}"],
                          capture_output=True).returncode == 0


def write_graph(text: str, section: str) -> str:
    """The plan text with its Graph section replaced (or added before ## Envelope, else at the end)."""
    lines = text.split("\n")
    start = next((i for i, l in enumerate(lines) if l.strip() == "## Graph"), None)
    if start is None:
        at = next((i for i, l in enumerate(lines) if l.strip() == "## Envelope"), None)
        if at is None:
            return text.rstrip("\n") + "\n\n" + section
        return "\n".join(lines[:at]) + ("\n" if at else "") + section + "\n" + "\n".join(lines[at:])
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"^##\s", lines[i])), len(lines))
    rest = "\n".join(lines[end:])
    return "\n".join(lines[:start]) + ("\n" if start else "") + section + ("\n" + rest if rest else "")


def graph(ctx, plan: str, write: bool = False, base: str | None = None) -> dict:
    path = Path(plan)
    if not path.is_file():
        raise NotFound(f"no such plan file: {plan}")
    text = path.read_text(encoding="utf-8")
    rows = read_task_table(text)
    if rows is None:
        raise CheckFailed(f"{plan} has no task table under ## Tasks (docs/plan-tasks.md)")
    section = graph_section(rows)
    out = {"plan": str(path), "waves": [[r["id"] for r in w] for w in waves(rows)],
           "runs": {r["id"]: runner(r) for r in rows}, "graph": section, "written": False}
    if write:
        if re.match(r"^v[0-9]+$", path.resolve().parent.name):
            raise Refused(f"{plan} is a frozen copy (v<N>/): it is never written again")
        if base and _merged(path, base):
            raise Refused(f"{plan} is merged on {base}: a merged plan is approved and never edited")
        new = write_graph(text, section)
        if new != text:
            tmp = path.with_name(f".{path.name}.tmp")
            tmp.write_text(new, encoding="utf-8")
            os.replace(tmp, path)
            out["written"] = True
    return out


# --------------------------------------------------------------------------
# CLI

def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("plan needs a subcommand: freeze, check, graph")
    sub, rest = argv[0], argv[1:]
    if sub == "freeze":
        p = records._parser("plan freeze")
        p.add_argument("--factory", required=True)
        p.add_argument("--slug", required=True)
        p.add_argument("--lead-number", type=int)
        a = records._parse(p, rest)
        return freeze(ctx, a.factory, a.slug, a.lead_number)
    if sub == "check":
        p = records._parser("plan check")
        p.add_argument("--factory", required=True)
        p.add_argument("--slug", required=True)
        p.add_argument("--version", type=int, required=True)
        p.add_argument("--request", required=True)
        a = records._parse(p, rest)
        return check(ctx, a.factory, a.slug, a.version, a.request)
    if sub == "graph":
        p = records._parser("plan graph")
        p.add_argument("--plan", required=True)
        p.add_argument("--write", action="store_true")
        p.add_argument("--base")
        a = records._parse(p, rest)
        return graph(ctx, a.plan, a.write, a.base)
    raise UsageError(f"unknown subcommand: plan {sub}")
