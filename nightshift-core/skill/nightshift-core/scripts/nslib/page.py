"""The control page's data (plan control-page, S6 T2): ``status/page.json``.

Built by ``status rebuild`` (the orchestrator), last, from the other status
files, the leads' status files, run records, change records, the ledger and
the announcements only. It holds counts, orders and the inputs for each state,
never a state that depends on the clock (decision D1): the page decides block
states, health problems and the status line when it is viewed.
docs/formats.md, "Control page data", and schemas/records/page.json give the
fields.

Two rules hold everywhere:

- Every entry names the file it came from (``source``).
- A file that can't be read is listed in ``health_inputs.status_files`` with
  ``readable: false`` and named in the notes; a block built from it carries no
  state inputs, so the page shows it as unknown, never ok. Nothing here stops
  the rebuild.

Each block icon's count is the length of the list it opens, both made here
from one source, so a count can't disagree with its list.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import os
import re
import secrets as _secrets

from . import NotFound, NsError, Refused, UsageError, ledger, records

STANDING_LIMIT = 93600  # seconds: 26 hours of silence for a lead, the steward or the orchestrator
LONG_RUNNING = ("lead", "steward", "orchestrator")
AGENT_STATES = ("running", "waiting", "blocked", "idle", "paused", "stale")
STAGES = ("in", "triage", "queue", "plan", "build", "review", "waiting_on_owner")
READING_LINE = 85
LATEST_MAX = 20  # the newest entries of the Latest feed; older ones stay in their own files
WAITING = "status/waiting.json"
AGENTS = "status/agents.json"
TOOLS = "status/tools.json"
FLOW = "status/flow.json"
RELEASES = "status/releases.json"
SCHEDULES = "status/schedules.json"
GLOBAL_FILES = (WAITING, AGENTS, SCHEDULES, TOOLS, FLOW, RELEASES)


# --------------------------------------------------------------------------
# Reading files: one record of what was read
# --------------------------------------------------------------------------

class Reader:
    """Reads JSON status files once, and lists each with its written_at, or as unreadable."""

    def __init__(self, root: Path, notes: list):
        self.root, self.notes = Path(root), notes
        self.files: list[dict] = []
        self.cache: dict = {}

    def json(self, rel: str, required: bool = False):
        """The file's data; None if it is missing (listed only when ``required``) or can't be read."""
        if rel in self.cache:
            return self.cache[rel]
        p = self.root / rel
        data, entry = None, None
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                written = data.get("written_at") if isinstance(data, dict) else None
                records.parse_time(written)
                entry = {"path": rel, "readable": True, "written_at": written}
            except (OSError, ValueError, NsError, TypeError):
                data, entry = None, {"path": rel, "readable": False, "written_at": None}
                self.notes.append(f"{rel} can't be read; the page shows what comes from it as unknown")
            if not isinstance(data, dict):
                data = None
        elif required:
            entry = {"path": rel, "readable": False, "written_at": None}
            self.notes.append(f"{rel} is missing; the page shows what comes from it as unknown")
        if entry:
            self.files.append(entry)
        self.cache[rel] = data
        return data

    def readable(self, rel: str) -> bool:
        return any(f["path"] == rel and f["readable"] for f in self.files)


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _short(text, fallback: str) -> str:
    s = " ".join(str(text or "").split()) or fallback
    return s if len(s) <= 40 else s[:39].rstrip() + "…"


def _record(root: Path, rel: str):
    try:
        fields, _ = records.read(root / rel)
        return fields
    except NsError:
        return None


# --------------------------------------------------------------------------
# needs_you
# --------------------------------------------------------------------------

def _icon(item: dict, urgency) -> str:
    kind = item.get("kind")
    if item.get("blocks_incident") or (kind == "approval" and urgency == "now"):
        return "urgent"
    if kind == "approval":
        return "change" if item.get("for") == "change" else "approve"
    return {"question": "question", "todo": "todo", "fyi": "fyi"}.get(kind, "question")


def _report_day(root: Path, lessons: list, ns: dict) -> str:
    """The day of the newest daily report (where doc edits are listed); before any report, the newest edit's day.

    Read from files, not the clock, so page.json doesn't change at midnight by itself.
    """
    from .report import report_files
    files = report_files(root)
    if files:
        return files[-1].name[:10]
    newest = max(str(x.get("since")) for x in lessons)
    try:
        from zoneinfo import ZoneInfo
        return records.parse_time(newest).astimezone(ZoneInfo(str(ns.get("time_zone") or "UTC"))).date().isoformat()
    except Exception:
        return newest[:10]


def needs_you(root: Path, waiting, ns: dict) -> list:
    """Every open waiting item in the fixed order; doc edits folded into one last line."""
    groups = {"incident": [], "doable": [], "held": []}
    lessons = []
    for it in (waiting or {}).get("items") or []:
        if not isinstance(it, dict) or not it.get("number"):
            continue
        if it.get("kind") == "lesson":
            lessons.append(it)
            continue
        req = _record(root, f"requests/{it.get('request')}.md") or {}
        group = "incident" if it.get("blocks_incident") else ("held" if it.get("held_by_freeze") else "doable")
        groups[group].append({
            "group": group, "number": it["number"], "request": it.get("request"), "kind": it.get("kind"),
            "for": it.get("for") if it.get("kind") == "approval" else None,
            "icon": _icon(it, req.get("urgency")), "factory": it.get("factory"), "short": it.get("short"),
            "since": it.get("since"), "unblocks": len(it.get("unblocks") or []),
            "command": f"show {it['number']}", "source": WAITING})
    order = lambda x: (-x["unblocks"], str(x["since"] or ""))  # most unblocked first, then oldest
    out = sorted(groups["incident"], key=order) + sorted(groups["doable"], key=order) \
        + sorted(groups["held"], key=order)
    if lessons:
        n = len(lessons)
        out.append({"group": "doc_edits", "count": n, "numbers": [x["number"] for x in lessons],
                    "since": min(str(x.get("since")) for x in lessons),
                    "short": f"{n} doc edit{'s' if n != 1 else ''} in today's report",
                    "command": f"show report {_report_day(root, lessons, ns)}", "source": WAITING})
    return out


# --------------------------------------------------------------------------
# blocks
# --------------------------------------------------------------------------

def _status_rels(root: Path, base: str) -> list[str]:
    """The lead's status files under a factory folder: status.json and every status-<area>.json, as flow.py reads them.

    With none, status.json, so the block names the file it is missing.
    """
    d = root / base
    rels = [f"{base}/{p.name}" for p in sorted(d.glob("status.json")) + sorted(d.glob("status-*.json"))]
    return rels or [f"{base}/status.json"]


# The worst state first: one area blocked makes the factory's block blocked. running is
# worse than paused and idle here because it says work is still moving somewhere.
STATE_RANK = ("incident", "blocked", "setup", "running", "paused", "idle", "ended")


def _merge(rels: list, statuses: list) -> dict:
    """One status for a factory with areas. written_at is the oldest file's, so the page's
    not-heard-from check fires when any area goes quiet; state and reason are the worst area's."""
    rank = lambda st: STATE_RANK.index(st) if st in STATE_RANK else len(STATE_RANK)
    pairs = list(zip(rels, statuses))
    oldest = min(pairs, key=lambda x: str(x[1].get("written_at") or ""))
    worst = min(pairs, key=lambda x: rank(x[1].get("state")))
    tasks = [t for _, st in pairs for t in st.get("tasks") or [] if isinstance(t, dict)]
    taken = [t for _, st in pairs for t in st.get("taken") or [] if isinstance(t, dict)]
    goals = [g for _, st in pairs for g in st.get("goals") or []]
    return {"source": oldest[0], "written_at": oldest[1].get("written_at"), "state": worst[1].get("state"),
            "reason": worst[1].get("reason"), "tasks": tasks, "taken": taken, "goals": goals}


def _rules(root: Path, factory: str) -> dict:
    from . import effective
    try:
        rules, _ = effective.effective(root, factory)
        return rules or {}
    except NsError:
        return {}


def _goal(status: dict, rules: dict):
    from .endcheck import read_target
    for g in status.get("goals") or []:
        if not isinstance(g, dict):
            continue
        value, target = _num(g.get("value")), _num(g.get("target"))
        if value is None or target is None or not g.get("measured_at"):
            return None
        gid = str(g.get("goal") or "").split(":")[0].strip()
        gid = gid.split()[0] if gid else ""
        defined = next((d for d in rules.get("goals") or [] if isinstance(d, dict) and d.get("id") == gid), {})
        parsed = read_target(defined.get("target"))
        sign = parsed[0] if parsed else None
        better = "higher" if sign in (">", ">=", "\u2265") else "lower" if sign in ("<", "<=", "\u2264") else None
        return {"goal": str(g.get("goal")), "value": value, "target": target,
                "pace_needed": _num(g.get("pace_needed")), "measured_at": g["measured_at"],
                "measured_from": str(g.get("source") or ""), "better": better}
    return None


def _stuck(flow, factory: str):
    """A stage with a blocked item first (oldest blocked wait wins), else the one furthest toward its limit."""
    stages = (((flow or {}).get("factories") or {}).get(factory) or {}).get("stages") or {}
    rows = []
    for name in STAGES:
        st = stages.get(name)
        if not isinstance(st, dict) or not _num(st.get("limit")):
            continue
        count, blocked = _num(st.get("count")) or 0, _num(st.get("blocked")) or 0
        if not count and not blocked:
            continue
        rows.append((name, st, int(blocked), _num(st.get("oldest_blocked_wait")), _num(st.get("oldest_wait"))))
    if not rows:
        return None
    blocked = [r for r in rows if r[2]]
    if blocked:
        name, st, *_ = max(blocked, key=lambda r: r[3] or 0)
    else:
        name, st, *_ = max(rows, key=lambda r: (r[4] or 0) / r[1]["limit"])
    as_int = lambda v: int(v) if _num(v) is not None and v >= 0 else None
    return {"stage": name, "oldest_wait": as_int(st.get("oldest_wait")), "limit": int(st["limit"]),
            "blocked": int(_num(st.get("blocked")) or 0), "oldest_blocked_wait": as_int(st.get("oldest_blocked_wait")),
            "source": FLOW}


def _open_work(root: Path, base: str, status: dict) -> int:
    tasks = [t for t in status.get("tasks") or [] if isinstance(t, dict) and t.get("stage") != "done"]
    taken = {t.get("intake") for t in status.get("taken") or [] if isinstance(t, dict)}
    intake = [p for p in (root / base / "intake").glob("*.md") if p.stem not in taken]
    return len(tasks) + len(intake)


def _run_deadline(root: Path, base: str, rules: dict):
    """The open run's start plus the definition's run deadline; None when no run is open."""
    from .plans import _minutes
    minutes = _minutes(((rules.get("envelope") or {}).get("deadline")))
    if minutes is None:
        return None
    open_starts = []
    for p in (root / base / "runs").glob("*/*.md"):
        f = _record(root, p.relative_to(root).as_posix())
        if not f or f.get("result") is not None:
            continue
        start = (f.get("trigger") or {}).get("at") if isinstance(f.get("trigger"), dict) else None
        try:
            open_starts.append(records.parse_time(start or f.get("written_at")))
        except (NsError, TypeError):
            continue
    if not open_starts:
        return None
    end = max(open_starts) + timedelta(minutes=minutes)
    return records.now_iso(records.make_ctx(root, now=end))


def _changes(root: Path) -> list:
    """(event, change record) for every applied change, oldest first."""
    try:
        events = ledger.events(root, kind="change")
    except NsError:
        return []
    out = []
    for e in events:
        src = e.get("source") or {}
        rel = src.get("path") or src.get("id") if isinstance(src, dict) else None
        rel = rel or (str(src)[5:] if isinstance(src, str) and src.startswith("file:") else None)
        out.append((e, _record(root, rel) if rel else None))
    return out


def _ends(changes: list) -> dict:
    """factory -> (ended_at, archive folder or None) from the newest applied end of each factory.

    ended_at is the end change's ledger event (apply writes it at its first step). The archive
    folder is the path the end's archive step recorded in the change file once it moved the folder.
    """
    from .apply import end_blocks
    out = {}
    for e, rec in changes:
        if not rec:
            continue
        steps = [s for s in rec.get("steps") or [] if isinstance(s, dict)]
        for end in end_blocks(rec):
            f = end.get("factory") if isinstance(end, dict) else None
            if not isinstance(f, str):
                continue
            names = ("archive", f"archive:{f}")
            path = next((s.get("path") for s in steps if s.get("do") in names and s.get("path")), None)
            out[f] = (e.get("written_at"), path if isinstance(path, str) else None)
    return out


def _setup_todos(requests: dict, closed: set, factory: str) -> int:
    return sum(1 for r in requests.values() if r.get("factory") == factory and r.get("for") == "setup"
               and r.get("id") not in closed)


def _agent_row(a: dict) -> dict:
    state = a.get("state") if a.get("state") in AGENT_STATES else "stale"
    return {"role": a.get("role"), "kind": a.get("kind"), "state": state, "last_seen": a.get("last_seen")}


def _release(releases, factory: str):
    rows = [r for r in (releases or {}).get("releases") or [] if isinstance(r, dict) and r.get("factory") == factory]
    if not rows:
        return None
    r = max(rows, key=lambda x: str(x.get("done_at") or ""))
    check = (r.get("check") or {}).get("state") if isinstance(r.get("check"), dict) else r.get("check")
    return {"number": r.get("number"), "short": _short(r.get("short"), r.get("number") or "release"),
            "check": check if check in ("waiting", "verified", "failed", "unverifiable") else "waiting",
            "done_at": r.get("done_at"), "source": RELEASES}


def factory_block(root: Path, rd: Reader, factory: str, ctx_data: dict, base: str | None = None,
                  ended_at=None) -> dict:
    """The block of one factory, read from its folder (``base``: factories/<name>, or its archive folder once ended)."""
    base = base or f"factories/{factory}"
    rels = _status_rels(root, base)
    statuses = [rd.json(r, required=True) for r in rels]
    ok = all(st is not None for st in statuses)
    status = _merge(rels, statuses) if ok else None
    rel = status["source"] if ok else next(r for r, st in zip(rels, statuses) if st is None)
    rules = _rules(root, factory)
    waiting_items = [it for it in (ctx_data["waiting"] or {}).get("items") or []
                     if isinstance(it, dict) and it.get("factory") == factory and it.get("kind") != "lesson"
                     and it.get("number")]
    # The same order as needs_you, so the icon's list reads like the page's list.
    order = {x["number"]: i for i, x in enumerate(ctx_data["needs_you"]) if x.get("number")}
    nums = sorted((it["number"] for it in waiting_items), key=lambda n: order.get(n, len(order)))
    agents = [_agent_row(a) for a in ctx_data["agents"] if a.get("factory") == factory]
    tasks = (status or {}).get("tasks") or []
    building = [t.get("id") for t in tasks if t.get("stage") == "build"]
    blocked = [t.get("id") for t in tasks if t.get("blocked")]
    return {
        "name": factory, "kind": "factory", "source": rel, "readable": ok,
        "written_at": status.get("written_at") if ok else None,
        "state": status.get("state") if ok else None,
        "reason": status.get("reason") if ok else None,
        "open_work": _open_work(root, base, status) if ok else 0,
        "run_deadline": _run_deadline(root, base, rules),
        "ended_at": ended_at,
        "setup_todos_open": _setup_todos(ctx_data["requests"], ctx_data["closed"], factory),
        "goal": _goal(status, rules) if ok else None,
        "stuck": _stuck(ctx_data["flow"], factory),
        "icons": {
            # Incidents come with S14: until then the icon is greyed, never ok.
            "incident": {"key": None, "source": None},
            "release": _release(ctx_data["releases"], factory),
            "needs_you": {"count": len(nums), "items": nums, "source": WAITING},
            "agents": {"running": sum(1 for a in agents if a["state"] == "running"), "all": len(agents),
                       "items": agents, "source": AGENTS},
            "in_progress": {"count": len(building), "items": building, "source": rel},
            "blocked": {"count": len(blocked), "items": blocked, "source": rel},
        },
    }, list(zip(rels, statuses))


def _threads(agents: list, ns: dict) -> dict:
    in_use = sum(1 for a in agents if not a.get("standing") and a.get("kind") not in LONG_RUNNING)
    mx = _num(ns.get("threads_max"))
    return {"in_use": in_use, "max": int(mx) if mx and mx >= 1 else 1, "source": AGENTS}


# --------------------------------------------------------------------------
# health_inputs, latest, freeze
# --------------------------------------------------------------------------

def _tools_failing(tools) -> list:
    out = []
    for t in (tools or {}).get("tools") or []:
        if not isinstance(t, dict) or not t.get("last_error_at"):
            continue
        try:
            if t.get("last_success_at") and \
                    records.parse_time(t["last_success_at"]) >= records.parse_time(t["last_error_at"]):
                continue
        except NsError:
            pass
        out.append({"name": t.get("name"), "last_error_at": t["last_error_at"], "last_error": t.get("last_error") or "",
                    "last_success_at": t.get("last_success_at"), "source": TOOLS})
    return out


def _brief_limit(a: dict):
    """A transitory agent's limit: the seconds from its start to its brief's deadline; None if either is missing."""
    try:
        span = records.parse_time(a.get("deadline")) - records.parse_time(a.get("started_at"))
    except (NsError, TypeError):
        return None
    return max(0, int(span.total_seconds()))


def _health_agents(agents: list, notes: list) -> list:
    for a in agents:
        if a.get("kind") not in LONG_RUNNING and a.get("state") == "running" and not a.get("deadline"):
            notes.append(f"{a.get('role')} has no deadline in {AGENTS}: its silence has no limit on the page")
    return [{"role": a.get("role"), "kind": a.get("kind"), "factory": a.get("factory"),
             "state": a.get("state") if a.get("state") in AGENT_STATES else "stale",
             "last_seen": a.get("last_seen"),
             "limit": STANDING_LIMIT if a.get("kind") in LONG_RUNNING else _brief_limit(a),
             "source": AGENTS} for a in agents]


def _readings(statuses: dict, leads: dict) -> list:
    """The newest reading in each factory's lead status files (every area's), against the 85% line."""
    out = []
    for factory, files in statuses.items():
        rows = [(rel, r) for rel, status in files for r in (status or {}).get("readings") or []
                if isinstance(r, dict) and r.get("at")]
        if not rows or not leads.get(factory):
            continue
        rel, r = max(rows, key=lambda x: str(x[1]["at"]))
        vals = {k: _num(r.get(k)) for k in ("memory", "cpu", "disk")}
        out.append({"factory": factory, "role": leads[factory], "at": r["at"], **vals, "line": READING_LINE,
                    "over": [k for k, v in vals.items() if v is not None and v >= READING_LINE], "source": rel})
    return out


def _latest(root: Path, releases, changes: list) -> list:
    rows = []
    for r in (releases or {}).get("releases") or []:
        if isinstance(r, dict) and r.get("done_at"):
            check = (r.get("check") or {}).get("state") if isinstance(r.get("check"), dict) else r.get("check")
            rows.append({"type": "release", "at": r["done_at"], "id": r.get("effect"), "number": r.get("number"),
                         "short": _short(r.get("short"), r.get("number") or "release"), "factory": r.get("factory"),
                         "check": check if check in ("waiting", "verified", "failed", "unverifiable") else "waiting",
                         "source": RELEASES})
    for e, rec in changes:
        rows.append({"type": "change", "at": e.get("written_at"), "id": e.get("change") or e.get("id"), "number": None,
                     "short": _short((rec or {}).get("short"), "change"), "factory": e.get("factory"),
                     "check": None, "source": e.get("path")})
    try:
        sent = [e for e in ledger.events(root, kind="announcement") if e.get("action") == "sent"]
    except NsError:
        sent = []
    for e in sent:
        aid = e.get("announcement")
        ann = _record(root, f"announcements/{aid}/announcement.md") or {}
        rows.append({"type": "announcement", "at": e.get("written_at"), "id": aid, "number": None,
                     "short": _short(ann.get("text"), "announcement"), "factory": e.get("factory"),
                     "check": None, "source": e.get("path")})
    rows = [r for r in rows if r["at"] and r["id"]]
    rows.sort(key=lambda r: (str(r["at"]), r["id"]), reverse=True)
    return rows[:LATEST_MAX]


def _freeze(root: Path) -> list:
    base = root / "announcements"
    try:
        ended = {e.get("announcement") for e in ledger.events(root, kind="announcement") if e.get("action") == "ended"}
    except NsError:
        ended = set()
    out = []
    for p in sorted(base.glob("*/announcement.md")) if base.is_dir() else []:
        rel = p.relative_to(root).as_posix()
        a = _record(root, rel)
        if not a or not a.get("holds") or a.get("id") in ended:
            continue
        out.append({"announcement": a["id"], "audience": str(a.get("audience")), "holds": list(a["holds"]),
                    "ends_at": a.get("expires_at"), "source": rel})
    out.sort(key=lambda x: (str(x["ends_at"]), x["announcement"]))
    return out


# --------------------------------------------------------------------------
# The whole file
# --------------------------------------------------------------------------

def build(ctx, ns: dict, requests: dict, notes: list) -> dict:
    """page.json's fields (without skill and written_at)."""
    root = Path(ctx.root)
    rd = Reader(root, notes)
    waiting = rd.json(WAITING, required=True)
    agents_file = rd.json(AGENTS, required=True)
    rd.json(SCHEDULES)
    tools = rd.json(TOOLS)
    flow = rd.json(FLOW)
    releases = rd.json(RELEASES)
    agents = [a for a in (agents_file or {}).get("agents") or []
              if isinstance(a, dict) and a.get("state") != records.ENDED]
    try:
        closed = {e.get("request") for e in ledger.events(root, kind=("approval", "answer", "withdrawn", "expired"))}
    except NsError:
        closed = set()
    changes = _changes(root)
    data = {"waiting": waiting, "agents": agents, "flow": flow, "releases": releases, "changes": changes,
            "requests": requests, "closed": closed}
    data["needs_you"] = needs_you(root, waiting, ns)
    factories = [f for f in ns.get("factories") or [] if isinstance(f, str)]
    blocks, statuses = [], {}
    leads = {a.get("factory"): a.get("role") for a in agents if a.get("kind") == "lead"}
    ends = _ends(changes)
    for f in factories:
        ended_at, archived = ends.get(f, (None, None))
        if archived and (root / "factories" / f).is_dir():
            ended_at, archived = None, None  # made again after an earlier end: a running factory
        b, statuses[f] = factory_block(root, rd, f, data, archived, ended_at)
        blocks.append(b)
    # An ended factory leaves nightshift.yaml; its block stays, read from its archive folder.
    # page.json keeps it with ended_at, and the page drops it 7 days after (D1: no clock here).
    for f, (ended_at, archived) in sorted(ends.items(), key=lambda x: (str(x[1][0]), x[0])):
        if f in factories:
            continue
        b, statuses[f] = factory_block(root, rd, f, data, archived, ended_at)
        blocks.append(b)
    threads = _threads(agents, ns)
    blocks.append({"name": "orchestrator", "kind": "orchestrator", "source": AGENTS,
                   "readable": agents_file is not None,
                   "written_at": agents_file.get("written_at") if agents_file else None, "threads": threads})
    old = records.read_json(root / "status" / "page.json", None) if (root / "status" / "page.json").is_file() else None
    published = _published(old)
    return {
        "role": ctx.role,
        "needs_you": data["needs_you"],
        "blocks": blocks,
        "health_inputs": {"tools_failing": _tools_failing(tools), "agents": _health_agents(agents, notes),
                          "threads": threads, "readings": _readings(statuses, leads), "status_files": rd.files},
        "latest": _latest(root, releases, changes),
        "freeze": _freeze(root),
        "published": published,
    }


# --------------------------------------------------------------------------
# status publish: the orchestrator records the page's artifact id (it publishes nothing)
# --------------------------------------------------------------------------

PUBLISHED = ("artifact", "recorded_at", "replaced")


def _published(old) -> dict:
    """``published`` as the last page.json had it: the id and, once ``status publish`` set it,
    ``recorded_at`` and ``replaced``. ``status rebuild`` keeps all three."""
    pub = old.get("published") if isinstance(old, dict) else None
    pub = pub if isinstance(pub, dict) else {}
    return {"artifact": pub.get("artifact"), **{k: pub[k] for k in PUBLISHED[1:] if k in pub}}


def _check_published(pub: dict) -> list[str]:
    """What page.json's schema refuses in ``published`` (its patterns, read from the schema)."""
    sch = records.schema("page")
    props = sch["properties"]["published"]["properties"]
    node = sch["$defs"]["artifact_id"]
    id_re = re.compile(node["pattern"])

    def ok(v):
        return isinstance(v, str) and node["minLength"] <= len(v) <= node["maxLength"] and id_re.fullmatch(v)
    out = [f"{k}={pub.get(k)!r} isn't an artifact id ({node['description']})" for k in ("artifact", "replaced")
           if pub.get(k) is not None and not ok(pub[k])]
    if pub.get("recorded_at") is not None and not records.common_pattern("timestamp").fullmatch(str(pub["recorded_at"])):
        out.append(f"recorded_at={pub['recorded_at']!r} isn't a timestamp")
    out += [f"published has an unknown field {k}" for k in pub if k not in props]
    return out


def publish(ctx, artifact: str, replace: bool = False) -> dict:
    """Set ``published.artifact`` (with ``recorded_at`` and ``replaced``) in status/page.json and
    keep every other field. The same id again changes nothing; a different id needs ``replace``."""
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "orchestrator":
        raise Refused("only the orchestrator runs status publish")
    bad = _check_published({"artifact": artifact})
    if bad:
        raise UsageError(f"--artifact: {bad[0]}")
    path = Path(ctx.root) / "status" / "page.json"
    if not path.is_file():
        raise NotFound("no status/page.json: run status rebuild first")
    try:
        page = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise records.BadRecord(f"status/page.json can't be read ({exc}): run status rebuild") from None
    if not isinstance(page, dict):
        raise records.BadRecord("status/page.json isn't an object: run status rebuild")
    old = _published(page)
    result = {"artifact": artifact, "path": records.rel(ctx, path)}
    if old["artifact"] == artifact:
        return {**result, "replaced": old.get("replaced"), "written": False}
    if old["artifact"] is not None and not replace:
        raise Refused(f"the page is already published as {old['artifact']}: republish that artifact, "
                      "or pass --replace if it is gone")
    new = {"artifact": artifact, "recorded_at": records.now_iso(ctx), "replaced": old["artifact"]}
    bad = _check_published(new)
    if bad:
        raise UsageError("; ".join(bad))
    page["published"] = new
    missing = records.missing_fields("page", page)
    if missing:
        raise records.BadRecord(f"status/page.json lacks {', '.join(missing)}: run status rebuild")
    tmp = path.with_name(f".{path.name}.{_secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(page, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return {**result, "replaced": new["replaced"], "written": True}


def cli(argv, ctx) -> dict:
    if argv[:1] != ["publish"]:
        raise UsageError("usage: status publish --artifact ID [--replace]")
    p = records._parser("status publish")
    p.add_argument("--artifact", required=True)
    p.add_argument("--replace", action="store_true")
    a = records._parse(p, argv[1:])
    return publish(ctx, a.artifact, a.replace)
