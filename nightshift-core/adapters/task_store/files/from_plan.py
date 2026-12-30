"""``tasks from-plan``: tasks made from a work plan's task table.

Built on top of the task store operations only (``list``, ``get``,
``create``, ``update``, ``close``), so it works the same with any task
store adapter: one that wants it passes its own store object. The table
format and the rules are docs/plan-tasks.md; this file follows it.

The lead runs it once a plan version is approved (or may start), as
roles/lead.md says. It is repeatable: running it again for the same
version finishes what a crash left half done and otherwise changes
nothing (``unchanged``). Creations come before closes, so a crash never
leaves a row with no open task.

For version N > 1 it compares the table with the tasks of the latest
earlier version in the store, row by row:

- new row: created;
- ``touches`` or ``checks`` changed: ``paused``. The work so far continues
  as the v<N> task (same stage, history kept), with the blocked flag on,
  waiting on ``plan:<slug>/v<N>`` until the lead has checked it against
  the new row and runs ``tasks update --unblock``. The old task is closed
  as ``carried to v<N>``. A done task is never changed; its row, changed,
  is created afresh;
- unchanged row (other cells may differ, and the new task takes them):
  ``carried``, the same way but not blocked. A done task gets a done v<N>
  copy, so dependencies inside v<N> resolve;
- removed row: its open task is closed as ``superseded by v<N>``.

Splits (``T3.1``) logged in an earlier version follow their parent row
unless the new table lists them itself.
"""

from __future__ import annotations

import re
from pathlib import Path

from nslib import CheckFailed, NotFound, Refused, UsageError

HEADER = ["id", "title", "kind", "touches", "depends", "checks", "size"]
REQUIRED = ("id", "title", "kind", "checks", "size")
KINDS = ("build", "review", "research", "doc", "setup", "check")
SIZES = ("S", "M", "L")
ROW_ID = re.compile(r"^T[0-9]+(\.[0-9]+)*$")
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
PROVIDED = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*:[a-z][a-z0-9_]*(-[a-z0-9_]+)*$")
DECISION = re.compile(r"^decision:\S+$")
TITLE_MAX = 80


# --------------------------------------------------------------------------
# Reading the table
# --------------------------------------------------------------------------

def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def _list(cell: str) -> list[str]:
    return [x.strip() for x in cell.split(";") if x.strip()]


def read_table(text: str) -> list[dict]:
    """The rows of the task table under ``## Tasks``. UsageError if there is none."""
    lines = text.replace("\r\n", "\n").split("\n")
    in_tasks = False
    for i, line in enumerate(lines):
        if re.match(r"^##\s", line):
            in_tasks = line.strip() == "## Tasks"
            continue
        if in_tasks and line.strip().startswith("|") and _cells(line) == HEADER:
            rows = []
            for row in lines[i + 2:]:  # skip the |---| line
                if not row.strip().startswith("|"):
                    break
                cells = _cells(row)
                cells += [""] * (len(HEADER) - len(cells))
                rows.append(dict(zip(HEADER, cells[:len(HEADER)])) | {"_extra": cells[len(HEADER):]})
            return rows
    raise UsageError("no task table under '## Tasks' with the header | " + " | ".join(HEADER) + " |")


def split_touch(entry: str, places) -> tuple[str | None, str]:
    """(place, path) for a touches entry: ``<place>:<path>``, or a bare path (place None)."""
    place, sep, path = entry.partition(":")
    if sep and place in (places or ()):
        return place, path
    return None, entry


def touches_overlap(a: str, b: str, globs_overlap, places=()) -> bool:
    """Two touches overlap when they can name one path in one place (a bare path is in any place)."""
    pa, xa = split_touch(a, places)
    pb, xb = split_touch(b, places)
    return (pa is None or pb is None or pa == pb) and globs_overlap(xa, xb)


def check_limits(rows: list[dict], scope: dict, provides, glob_within) -> list[dict]:
    """Touches inside the area's scope, and other factories' names they really provide.

    ``scope`` maps a place to its patterns (None: touches aren't checked); with
    more than one place, each touch names its place. ``provides(factory)`` is that factory's provides list, or
    None if there is no such factory.
    """
    findings = []
    places = list(scope or {})
    for r in rows:
        rid = r["id"] or "?"
        for entry in _list(r["touches"]) if scope is not None else []:
            place, path = split_touch(entry, places)
            if place is None:
                if len(places) != 1:
                    findings.append({"row": rid, "problem": f"touch {entry!r} must name its place "
                                                            f"(<place>:<path>, places {', '.join(places) or 'none'})"})
                    continue
                place = places[0]
            if not any(glob_within(path, pat) for pat in scope.get(place) or []):
                findings.append({"row": rid, "problem": f"touch {entry!r} is outside the area's scope"})
        for dep in _list(r["depends"]):
            if PROVIDED.match(dep):
                other, name = dep.split(":", 1)
                given = provides(other)
                if given is None:
                    findings.append({"row": rid, "problem": f"depends on {dep}: no factory {other!r}"})
                elif name not in given:
                    findings.append({"row": rid, "problem": f"depends on {dep}: {other} doesn't provide {name!r}"})
    return findings


def check_table(rows: list[dict], globs_overlap, kinds=KINDS, places=()) -> list[dict]:
    """Every refusal in docs/plan-tasks.md, as findings {row, problem}."""
    findings = []
    ids = [r["id"] for r in rows]

    def add(row, problem):
        findings.append({"row": row, "problem": problem})

    seen = set()
    for r in rows:
        rid = r["id"] or "?"
        if any(x for x in r["_extra"]):
            add(rid, "more cells than columns (a cell can't hold a pipe)")
        for col in REQUIRED:
            if not r[col]:
                add(rid, f"missing {col}")
        if r["id"]:
            if not ROW_ID.match(r["id"]):
                add(rid, "id must be T<n> or T<n>.<m>")
            if r["id"] in seen:
                add(rid, "id repeated")
            seen.add(r["id"])
        if r["kind"] and r["kind"] not in kinds:
            add(rid, f"unknown kind {r['kind']!r}")
        if r["size"] and r["size"] not in SIZES:
            add(rid, f"unknown size {r['size']!r}")
        if len(r["title"]) >= TITLE_MAX:
            add(rid, f"title is {len(r['title'])} characters; keep it under {TITLE_MAX}")
        for dep in _list(r["depends"]):
            if ROW_ID.match(dep):
                if dep not in ids:
                    add(rid, f"depends on {dep}, which isn't in the table")
            elif not (PROVIDED.match(dep) or DECISION.match(dep)):
                add(rid, f"depends entry {dep!r} is not T<n>, <factory>:<name> or decision:<id>")

    graph = {r["id"]: [d for d in _list(r["depends"]) if d in ids] for r in rows if r["id"]}

    # Dependency loops.
    state = {}

    def visit(n, path):
        state[n] = 1
        for d in graph.get(n, []):
            if state.get(d) == 1:
                loop = path[path.index(d):] + [d] if d in path else [n, d]
                add(n, "dependency loop: " + " -> ".join(loop))
            elif not state.get(d):
                visit(d, path + [d])
        state[n] = 2

    for n in graph:
        if not state.get(n):
            visit(n, [n])

    # Rows that may run at once must not touch the same path.
    def reaches(a, b, seen=None):
        seen = seen or set()
        for d in graph.get(a, []):
            if d == b or (d not in seen and (seen.add(d) or reaches(d, b, seen))):
                return True
        return False

    keyed = [r for r in rows if r["id"] and _list(r["touches"])]
    for i, a in enumerate(keyed):
        for b in keyed[i + 1:]:
            if reaches(a["id"], b["id"]) or reaches(b["id"], a["id"]):
                continue
            hits = [f"{x} and {y}" for x in _list(a["touches"]) for y in _list(b["touches"])
                    if touches_overlap(x, y, globs_overlap, places)]
            if hits:
                add(a["id"], f"touches the same path as {b['id']} with no dependency between them: {hits[0]}")
    return findings


# --------------------------------------------------------------------------
# Making the tasks
# --------------------------------------------------------------------------

def _row_fields(row: dict, slug: str, version: int, plan: str) -> dict:
    base = f"{slug}/v{version}"
    deps = _list(row["depends"])
    checks = _list(row["checks"])
    return {
        "id": f"{base}/{row['id']}",
        "title": row["title"],
        "plan_task": f"{base}/{row['id']}",
        "kind": row["kind"],
        "size": row["size"],
        "touches": _list(row["touches"]),
        "checks": checks,
        "done_when": "; ".join(checks),
        "depends": [f"{base}/{d}" for d in deps if ROW_ID.match(d)],
        "waits_on": [d for d in deps if not ROW_ID.match(d)],
        "plan": plan,
        "plan_version": version,
    }


def _parse(task_id: str):
    slug, v, row = task_id.split("/")
    return slug, int(v[1:]), row


def _parent_row(row: str, rows: set) -> str | None:
    """The table row a task belongs to: itself, else its nearest listed parent (T3.1.2 -> T3.1 -> T3)."""
    while True:
        if row in rows:
            return row
        if "." not in row:
            return None
        row = row.rsplit(".", 1)[0]


SAME = ("title", "kind", "size", "touches", "checks", "done_when", "depends", "waits_on")


def from_plan(store, factory: str, plan: str, slug: str, version: int, lead_number, extra_kinds=(),
              scope: dict | None = None, provides=None) -> dict:
    """Create, carry, pause and supersede tasks for plan ``slug`` version ``version``.

    ``extra_kinds`` are the factory type's ``task_kinds`` (docs/config.md).
    ``scope`` (the lead's area scope) and ``provides`` (factory -> its provides,
    or None) come from the effective rules; without a factory config they are
    None and only the table itself is checked.
    """
    if not SLUG.match(slug or ""):
        raise UsageError(f"bad slug {slug!r}: lowercase letters, digits and single hyphens")
    if version < 1:
        raise UsageError("--version starts at 1")
    path = Path(plan)
    if not path.is_file():
        raise NotFound(f"no such plan file: {plan}")
    rows = read_table(path.read_text(encoding="utf-8"))
    try:
        from nslib.validate import glob_within, globs_overlap
    except ImportError:
        raise UsageError("the path overlap check (nslib.validate) isn't installed") from None
    findings = check_table(rows, globs_overlap, KINDS + tuple(extra_kinds or ()), list(scope or {}))
    if provides is not None:  # the factory has a config: check against its rules
        findings += check_limits(rows, scope, provides, glob_within)
    if findings:
        err = CheckFailed(f"{len(findings)} problem(s) in the task table; nothing created")
        err.result = {"findings": findings}
        raise err

    root = getattr(store, "root", None)
    gate = card_plan_gate(root, factory, path, slug, version) if root is not None else None

    plan_ref = path.as_posix()
    want = {r["id"]: _row_fields(r, slug, version, plan_ref) for r in rows}
    mine = {}  # version -> {row id: task fields}
    for t in store.list(factory):
        s, v, row = _parse(t["id"])
        if s == slug:
            mine.setdefault(v, {})[row] = store.get(t["id"], factory)["task"]
    later = [v for v in mine if v > version]
    if later:
        raise Refused(f"{slug} already has tasks for v{max(later)}; v{version} is older")

    result = {"created": [], "carried": [], "paused": [], "superseded": [], "unchanged": False}
    now = mine.get(version, {})

    # This version already has tasks: the table must be the same, else it is a new version.
    for row, task in now.items():
        listed = _parent_row(row, set(want))
        if listed is None:
            if task.get("stage") != "done":
                raise Refused(f"{task['id']} isn't in this table; a changed plan needs v{version + 1}")
            continue
        if row in want and any(task.get(k) != want[row][k] for k in ("touches", "checks", "done_when", "depends")):
            raise Refused(f"row {row} differs from its v{version} task; a changed plan needs v{version + 1}")

    earlier = [v for v in mine if v < version]
    prev = mine.get(max(earlier), {}) if earlier else {}
    listed = set(want)

    def changed(row):
        old = prev.get(row) or {}
        return old.get("touches") != want[row]["touches"] or old.get("checks") != want[row]["checks"]

    for row, fields in want.items():
        if row in now:
            continue
        old = prev.get(row)
        if old is None or (old.get("stage") == "done" and changed(row)):
            store.create(factory, fields, lead_number)
            result["created"].append(fields["id"])
            continue
        pause = changed(row) and old.get("stage") != "done"
        _carry(store, factory, old, fields, lead_number, f"plan:{slug}/v{version}" if pause else None)
        result["paused" if pause else "carried"].append(fields["id"])

    # Splits logged under an earlier row follow that row.
    for row, old in prev.items():
        parent = _parent_row(row, listed)
        if row in listed or row in now or parent is None:
            continue
        p = want[parent]
        fields = {k: old.get(k) for k in SAME} | {
            "id": f"{slug}/v{version}/{row}", "plan_task": p["id"], "plan": plan_ref,
            "plan_version": version, "decision": old.get("decision") or "carried",
        }
        pause = changed(parent) and old.get("stage") != "done"
        _carry(store, factory, old, fields, lead_number, f"plan:{slug}/v{version}" if pause else None)
        result["paused" if pause else "carried"].append(fields["id"])

    # Closes last: an earlier task closes once its continuation exists, or when its row is gone.
    exists = {t["id"] for t in store.list(factory)}
    for row, old in prev.items():
        if old.get("stage") == "done":
            continue
        if _parent_row(row, listed) is None:
            store.close(old["id"], factory, lead_number, f"superseded by v{version}")
            result["superseded"].append(old["id"])
        elif f"{slug}/v{version}/{row}" in exists:
            store.close(old["id"], factory, lead_number, f"carried to v{version}")

    result["unchanged"] = not any(result[k] for k in ("created", "carried", "paused", "superseded"))
    if gate is not None:
        result.update(gate)
    if earlier:
        result["compared_with"] = f"v{max(earlier)}"
    return result


# --------------------------------------------------------------------------
# Plans approved on a card (docs/plans card-plans, decision D2)
# --------------------------------------------------------------------------

ENVELOPE_HEADER = ["threads_at_once", "threads_in_total", "review_rounds", "deadline"]
DURATION = re.compile(r"^([0-9]+)(m|h|d)$")
MINUTES = {"m": 1, "h": 60, "d": 24 * 60}


def _minutes(value) -> int | None:
    m = DURATION.match(str(value or "").strip())
    return int(m.group(1)) * MINUTES[m.group(2)] if m else None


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


def beyond_envelope(plan_env: dict | None, factory_env: dict) -> list[str]:
    """What in the plan's envelope goes beyond the factory's. A missing table or an unreadable cell
    counts as beyond: a plan that doesn't show it fits asks the owner."""
    if plan_env is None:
        return ["the plan has no envelope table"]
    out = []
    pairs = (("threads_at_once", "threads_at_once"), ("threads_in_total", "threads_per_day"),
             ("review_rounds", "review_rounds"))
    for mine, theirs in pairs:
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


def _plan_hashes(entries) -> dict:
    return {h.get("effect"): h.get("hash") for h in entries or [] if isinstance(h, dict)}


def card_plan_gate(root, factory: str, path: Path, slug: str, version: int) -> dict | None:
    """For a plan in the factory's own plans folder (a plan approved on a card), refuse what may not start.

    None when the plan file isn't in ``factories/<factory>/plans/``: a plan approved by merge.
    Otherwise the plan must be the frozen ``<slug>/v<version>/work-plan.md`` (``plan freeze``), and it
    needs an owner's approval event whose hashes match the frozen files when (D2) the factory's
    effective mode isn't ``automatic``, the plan's envelope goes beyond the factory's, or a
    ``for: plan`` request was filed for this plan version. Result fields: ``approval_needed``
    (the reasons, [] when it may start without approval) and ``approval`` (the event's id, or None).
    """
    from nslib import effective, ledger, plans, records

    root = Path(root)
    base = (root / "factories" / factory / "plans").resolve()
    try:
        rel = path.resolve().relative_to(base)
    except ValueError:
        return None
    if rel.parts != (slug, f"v{version}", "work-plan.md"):
        raise Refused(f"a plan in the factory's plans folder starts only from its frozen copy, "
                      f"{slug}/v{version}/work-plan.md (plan freeze), not {rel.as_posix()}")
    now = _plan_hashes(plans.file_hashes(path.parent))

    try:
        rules, _ = effective.effective(root, factory)
    except NotFound:
        rules = {}
    reasons = []
    if rules.get("mode") != "automatic":
        reasons.append(f"the factory's mode is {rules.get('mode') or 'unset'}, not automatic")
    envelope = rules.get("envelope") if isinstance(rules.get("envelope"), dict) else {}
    reasons += beyond_envelope(read_envelope(path.read_text(encoding="utf-8")), envelope)
    plan_ref = f"{slug}/v{version}"
    for req in sorted((root / "requests").glob("*.md")) if (root / "requests").is_dir() else []:
        fields, _ = records.read(req)
        if fields.get("for") != "plan" or fields.get("factory") not in (None, factory):
            continue
        if fields.get("plan") == plan_ref or (fields.get("plan") is None and _plan_hashes(fields.get("hashes")) == now):
            reasons.append(f"request {fields.get('id')} asks the owner to approve {plan_ref}")
            break
    if not reasons:
        return {"approval_needed": [], "approval": None}

    for ev in reversed(ledger.events(root, kind="approval", factory=factory)):
        if ev.get("for") == "plan" and ev.get("approved_by") == "owner":
            got = _plan_hashes(ev.get("hashes"))
            if all(got.get(k) == h for k, h in now.items()):
                return {"approval_needed": reasons, "approval": ev.get("id")}
    err = Refused(f"{plan_ref} needs the owner's approval ({'; '.join(reasons)}), and no approval event "
                  f"matches the hashes of its frozen files; nothing created")
    err.result = {"approval_needed": reasons, "hashes": [{"effect": k, "hash": h} for k, h in now.items()]}
    raise err


def _carry(store, factory, old, fields, lead_number, pause=None):
    """Create the v<N> task that continues ``old``: same stage, owner and history.

    A done task gets a done copy, so dependencies inside v<N> resolve; the
    done task itself is never changed.
    """
    new = dict(fields)
    new["carried_from"] = old["id"]
    new["owner"] = old.get("owner")
    new["links"] = list(old.get("links") or [])
    new["labels"] = list(old.get("labels") or [])
    if old.get("stage") == "done":
        new["stage"] = "done"
        new["closed_reason"] = f"done in v{_parse(old['id'])[1]}"
        store.create(factory, new, lead_number)
        return
    new["stage"] = old.get("stage") or "ready"
    waits = list(fields.get("waits_on") or [])
    on = [w for w in (old.get("blocked_on") or []) if w not in waits]
    waits += on
    blocked = bool(old.get("blocked"))
    if pause:
        waits.append(pause)
        on.append(pause)
        blocked = True
    new["waits_on"], new["blocked"] = waits, blocked
    if on:
        new["blocked_on"] = on
    store.create(factory, new, lead_number)
