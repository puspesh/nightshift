"""Status files: rebuilt from the records, never the only copy of anything.

- ``status rebuild`` (orchestrator): ``status/waiting.json`` from requests and
  the ledger; ``schedules.json`` and ``tools.json`` from the applied config;
  ``agents.json`` is checked, not rebuilt; ``flow.json`` and ``releases.json``
  (nslib.flow, nslib.releases) after those; ``page.json`` last, from the others
  (nslib.page).
- ``status write`` (a factory's lead): its own ``factories/<name>/status.json``
  (``status-<area>.json`` with areas), checked against its lead number.
- ``agents set | raise-lead | end | remove`` (orchestrator): who holds each role.

A status file is rewritten only when its content changes, and carries
``written_at`` so readers can see its age.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import timezone
from pathlib import Path

from . import CheckFailed, NotFound, NsError, Refused, UsageError, ids, ledger, records

CLOSING = ("approval", "answer", "withdrawn", "expired")
CHECK_KINDS = ("verified", "failed", "unverifiable", "pending-check")
WAITING_KINDS = ("question", "todo", "fyi", "approval", "lesson")
PARTS = ("waiting", "agents", "schedules", "tools", "flow", "releases", "page")  # page last: it reads the others


def _orchestrator(ctx):
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "orchestrator":
        raise Refused(f"only the orchestrator runs {ctx.command or 'this'}")


def _status_dir(ctx) -> Path:
    return Path(ctx.root) / "status"


# --------------------------------------------------------------------------
# Config access (through T6's nslib.effective; parts that need it are skipped
# with a note until it exists)
# --------------------------------------------------------------------------

def _nightshift(ctx) -> dict:
    p = Path(ctx.root) / "nightshift.yaml"
    if not p.is_file():
        return {}
    data = records.parse_yaml(p.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _effective(ctx, factory, notes):
    try:
        from . import effective
        return effective.cli(["effective", "--factory", factory], ctx).get("effective") or {}
    except ImportError:
        notes.append(f"{factory}: config effective is not built yet; its parts were skipped")
    except NsError as exc:
        notes.append(f"{factory}: config effective failed ({exc}); its parts were skipped")
    return None


def _today(ctx, ns) -> str:
    try:
        from zoneinfo import ZoneInfo
        return ctx.now.astimezone(ZoneInfo(ns.get("time_zone") or "UTC")).date().isoformat()
    except Exception:
        return ctx.now.astimezone(timezone.utc).date().isoformat()


def _local_date(stamp, ns) -> str:
    t = records.parse_time(stamp)
    try:
        from zoneinfo import ZoneInfo
        return t.astimezone(ZoneInfo(ns.get("time_zone") or "UTC")).date().isoformat()
    except Exception:
        return t.astimezone(timezone.utc).date().isoformat()


# --------------------------------------------------------------------------
# waiting.json
# --------------------------------------------------------------------------

def _requests(ctx, findings):
    """Every readable request; an unreadable one is a finding, and the rest still count."""
    out = {}
    d = Path(ctx.root) / "requests"
    if d.is_dir():
        for p in sorted(d.glob("*.md")):
            if p.name.startswith("."):
                continue
            try:
                fields, _ = records.read(p)
            except records.BadRecord as exc:
                findings.append({"part": "waiting", "what": records.rel(ctx, p), "problem": str(exc)})
                continue
            out[fields.get("id") or p.stem] = fields
    return out


def build_waiting(ctx, notes, findings) -> dict:
    reqs = _requests(ctx, findings)
    closed = {e.get("request") for e in ledger.events(ctx.root, kind=CLOSING)}
    asked = {}
    for e in ledger.events(ctx.root, kind="asked"):
        if str(e.get("number", "")).startswith("R-") and e.get("request") not in asked:
            asked[e["request"]] = e
    open_ids = [r for r in reqs if r not in closed and reqs[r].get("kind") != "ask-orchestrator"]

    items = []
    for rid in open_ids:
        req, ev = reqs[rid], asked.get(rid)
        if ev is None or req.get("kind") not in WAITING_KINDS:
            continue
        item = {"number": ev["number"], "request": rid, "kind": req["kind"]}
        if req.get("for"):
            item["for"] = req["for"]
        item.update({
            "factory": req.get("factory"),
            "short": req.get("short") or "",
            "since": ev.get("written_at"),
            "unblocks": list(req.get("blocks") or []),
        })
        if req["kind"] == "approval" and _held_by_freeze(ctx, req):
            item["held_by_freeze"] = True
        if ev.get("card"):
            item["card"] = ev["card"]
        until = req.get("expires_at") or req.get("useful_until")
        if until:
            item["expires_at"] = until
        items.append(item)
    items.extend(_lesson_items(ctx, findings))
    items.sort(key=lambda i: (i["number"][0] != "R", int(i["number"].split("-")[1])))

    plan_prs = []
    for rid in open_ids:
        req = reqs[rid]
        if req.get("for") != "plan":
            continue
        ev = [str(x) for x in (req.get("evidence") or [])]
        pr = next((int(m[1]) for x in ev for m in [re.match(r"^pr:(\d+)", x)] if m), None)
        if pr is None or not req.get("factory"):
            continue
        entry = {"factory": req["factory"], "pr": pr}
        url = next((x for x in ev if x.startswith(("https://", "http://"))), None)
        if url:
            entry["url"] = url
        entry["since"] = req.get("written_at")
        entry["request"] = rid
        plan_prs.append(entry)

    last_check = {}
    for e in ledger.events(ctx.root, kind=CHECK_KINDS):
        last_check[e.get("effect_id")] = e
    pending = [
        {"effect_id": eid, "factory": e.get("factory"), "next_check_at": e.get("next_check_at")}
        for eid, e in last_check.items()
        if e.get("kind") == "pending-check" and e.get("factory")
    ]
    pending.sort(key=lambda x: str(x["next_check_at"]))

    return {"items": items, "plan_prs": plan_prs, "pending_checks": pending,
            "queued": _queued(ctx, reqs, open_ids, asked, items, notes)}


def _lesson_items(ctx, findings):
    """Each open L-number as a ``lesson`` item: its ``asked`` event, no ``doc-edit`` answer in the
    ledger, and the doc edit still ``open`` (not dropped). The control page folds them into one line."""
    from . import numbers  # numbers reads the ledger the same way; imported here to keep status light
    answered = {str(e.get("number")) for e in ledger.events(ctx.root, kind="doc-edit")}
    out = []
    for e in ledger.events(ctx.root, kind="asked"):
        num = str(e.get("number", ""))
        if not num.startswith("L-") or num in answered:
            continue
        path = numbers.doc_edit_path(ctx.root, str(e.get("request")))
        if path is None:
            findings.append({"part": "waiting", "what": num, "problem": f"no doc edit {e.get('request')}"})
            continue
        try:
            edit, _ = records.read(path)
        except records.BadRecord as exc:
            findings.append({"part": "waiting", "what": records.rel(ctx, path), "problem": str(exc)})
            continue
        if edit.get("state") != "open":
            continue
        doc = str(edit.get("doc") or "").rpartition("/")[2] or "a doc"
        out.append({"number": num, "request": e["request"], "kind": "lesson",
                    "factory": edit.get("factory"), "short": f"Doc edit to {doc}"[:40],
                    "since": e.get("written_at"), "unblocks": []})
        answered.add(num)
    return out


def _held_by_freeze(ctx, req) -> bool:
    """Whether a freeze holds an effect the approval is for, in its factory, for a role that will
    write that effect's intent.

    The effect types are the request's ``effect_type`` and ``hashes[].effect``; a request with
    neither (such as one ``for`` a merge) takes the registry entries whose ``executor.operation``
    is what it is for. The writers are the roles the entry's ``executor.who`` names: the
    orchestrator for an owner step, else the live agents of that kind in the factory.
    """
    from . import effective, effects  # here, not at the top: effects reads announcements, which import this module
    factory = req.get("factory")
    try:
        registry = (effective.effective(ctx.root, factory)[0].get("effects") or {}) if factory else {}
    except NsError:
        registry = {}
    types = [req.get("effect_type")] + [h.get("effect") for h in req.get("hashes") or [] if isinstance(h, dict)]
    types = [t for t in dict.fromkeys(types) if t]
    if not types:
        types = [name for name, e in registry.items()
                 if isinstance(e, dict) and (e.get("executor") or {}).get("operation") == req.get("for")]
    agents = records.load_agents(ctx.root)
    for t in types:
        who = ((registry.get(t) or {}).get("executor") or {}).get("who")
        if who is None:
            writers = [req.get("role")]
        else:
            writers = [a.get("role") for a in agents
                       if (a.get("kind") in who and a.get("factory") == factory)
                       or ("owner" in who and a.get("kind") == "orchestrator")]
            if "owner" in who and not any(a.get("kind") == "orchestrator" for a in agents):
                writers.append("orchestrator")
        # With no writer known, all and factory audiences still hold it.
        if any(effects.freeze_holding(ctx.root, ctx.now, t, factory, r) for r in dict.fromkeys(writers or [None])):
            return True
    return False


def _queued(ctx, reqs, open_ids, asked, items, notes):
    """Open requests not yet asked because their factory reached a cap.

    The caps are the factory's effective ``asks_per_day`` (asked events
    today, in the project's time zone) and ``approvals_waiting_max`` (open
    approval items), so nothing outside the records decides what is held.
    """
    waiting = [r for r in open_ids if r not in asked and reqs[r].get("kind") in WAITING_KINDS]
    if not waiting:
        return []
    ns = _nightshift(ctx)
    today = _today(ctx, ns)
    out, eff_cache = [], {}
    for rid in waiting:
        req = reqs[rid]
        f = req.get("factory")
        if not f:
            continue
        if f not in eff_cache:
            eff_cache[f] = _effective(ctx, f, notes)
        eff = eff_cache[f]
        if not eff:
            continue
        cap = None
        per_day = eff.get("asks_per_day")
        if isinstance(per_day, int):
            today_count = sum(1 for e in ledger.events(ctx.root, kind="asked", factory=f)
                              if str(e.get("number", "")).startswith("R-")  # doc edits never count
                              and e.get("written_at") and _local_date(e["written_at"], ns) == today)
            if today_count >= per_day:
                cap = "asks_per_day"
        max_wait = eff.get("approvals_waiting_max")
        if cap is None and req.get("kind") == "approval" and isinstance(max_wait, int):
            if sum(1 for i in items if i["kind"] == "approval" and i["factory"] == f) >= max_wait:
                cap = "approvals_waiting_max"
        if cap:
            out.append({"request": rid, "factory": f, "cap": cap, "since": req.get("written_at")})
    return out


# --------------------------------------------------------------------------
# schedules.json and tools.json
# --------------------------------------------------------------------------

def _last_change(ctx, factory):
    evs = [e for e in ledger.events(ctx.root, kind="change") if e.get("factory") == factory]
    return evs[-1].get("change") if evs else None


def _lead(eff, area=None):
    for name, a in (eff.get("agents") or {}).items():
        if isinstance(a, dict) and a.get("kind") == "lead" and (area is None or a.get("area") in (None, area)):
            return name
    return None


def build_schedules(ctx, notes, findings) -> dict:
    """Schedules from config. ``change`` is the change that created each one: an
    existing entry keeps its change; a new one gets its factory's latest change."""
    ns = _nightshift(ctx)
    prev = {(s.get("factory"), s.get("role"), s.get("when")): s
            for s in (records.read_json(_status_dir(ctx) / "schedules.json", {}) or {}).get("schedules", [])}
    out = []

    def add(factory, role, when, zone, on, by=None):
        sid = f"{factory or 'project'}:{role}:{when}"
        old = prev.get((factory, role, when), {})
        change = old.get("change") or by or _last_change(ctx, factory)
        if change is None:
            findings.append({"part": "schedules", "what": sid, "problem": "no applied change explains it"})
            return
        out.append({"id": sid, "kind": "schedule", "role": role, "factory": factory, "when": when,
                    "time_zone": zone, "on": on, "change": change,
                    "last_run_at": old.get("last_run_at")})

    from . import apply  # a paused factory's schedules stay off until its resume is applied
    paused = apply.paused(ctx.root)
    # The steward's daily run from its time; the daily report and weekly review only once an applied
    # change switched them on (init, or a change the owner approved), never from a time in the config
    # alone. After /factory remove they stay listed, switched off, until a later init.
    live = apply.removed(ctx.root) is None
    on = apply.switched_on(ctx.root)
    if ns.get("steward"):
        add(None, "steward", str(ns["steward"]), ns.get("time_zone"), live)
    for key in ("daily_report", "weekly_review"):
        if ns.get(key) and key in on:
            add(None, "steward", str(ns[key]), ns.get("time_zone"), live, on[key])
    for f in ns.get("factories") or []:
        eff = _effective(ctx, f, notes)
        if not eff:
            continue
        for t in eff.get("triggers") or []:
            if t.get("kind") != "schedule" or not t.get("cron"):
                continue
            m = re.match(r"^CRON_TZ=(\S+)\s+(.*)$", t["cron"])
            zone, when = (m[1], m[2]) if m else (ns.get("time_zone"), t["cron"])
            role = _lead(eff, t.get("area"))
            if role is None:
                findings.append({"part": "schedules", "what": f"{f}:{t['cron']}", "problem": "no lead to wake"})
                continue
            add(f, role, when, zone, t.get("enabled", True) is not False and f not in paused)
    return {"schedules": out}


def tool_key(tool: dict) -> str | None:
    """What a factory's tool is behind its name: its service role, or ``connector:<name>``.

    tools.json is keyed by this, so two factories that name a tool the same never
    share an entry, and two names for one service share theirs.
    """
    if not isinstance(tool, dict):
        return None
    if tool.get("role"):
        return tool["role"]
    if tool.get("connector"):
        return f"connector:{tool['connector']}"
    return None


# tools.json keys other commands fill, kept as they are by a rebuild: the relay line comes from
# ``relay health`` and ``relay keys`` (nslib.relay). ``triage`` and ``last_alert_test`` are built by
# the rebuild itself from the event intake items ``triage take`` files (S14, _alert_lines), and kept
# when there are none yet.
TOOLS_KEPT = ("relay", "triage", "last_alert_test")
ALERT_TEST_TAKE_S = 5 * 60  # a test alert not taken by its first still-down repeat's time has failed


def _alert_lines(ctx, ns) -> dict:
    """tools.json's ``triage`` and ``last_alert_test``, from every factory's event intake items.

    ``triage``: ``run_today`` the lines taken today (one per key: a repeat files nothing new), and
    ``running`` those no lead has taken or turned down yet. ``last_alert_test``: the newest test alert's intake
    item as ``event``, ``passed`` once a lead took it, ``failed`` when none had 5 minutes after it was
    taken; until then the earlier value stays."""
    from . import flow
    root = Path(ctx.root)
    items, decided = [], {}
    for f in ns.get("factories") or []:
        fdir = root / "factories" / str(f)
        for i in flow._md_records(fdir / "intake"):
            if i.get("kind") == "event" and i.get("incident_key") and i.get("triaged_at"):
                items.append((str(f), i))
        try:
            statuses = flow._statuses(root, str(f))
        except records.BadRecord:
            statuses = []
        for st in statuses:
            for entry in st.get("taken") or []:
                if isinstance(entry, dict) and entry.get("intake"):
                    decided.setdefault(entry["intake"], entry.get("decision"))
    out = {}
    if items:
        items.sort(key=lambda fi: (fi[1]["triaged_at"], str(fi[1].get("id"))))
        today = _today(ctx, ns)
        out["triage"] = {
            "running": sum(1 for _, i in items if decided.get(i.get("id")) not in ("taken", "rejected")),
            "run_today": sum(1 for _, i in items if _local_date(i["triaged_at"], ns) == today)}
        tests = [i for _, i in items if (i.get("fields") or {}).get("test") is True]
        if tests:
            t_ = tests[-1]
            if decided.get(t_.get("id")) == "taken":
                result = "passed"
            elif (ctx.now - records.parse_time(t_["triaged_at"])).total_seconds() >= ALERT_TEST_TAKE_S:
                result = "failed"
            else:
                result = None
            if result:
                out["last_alert_test"] = {"at": t_["triaged_at"], "result": result, "event": t_.get("id")}
    return out


def build_tools(ctx, notes) -> dict:
    ns = _nightshift(ctx)
    old_file = records.read_json(_status_dir(ctx) / "tools.json", {}) or {}
    prev = {t.get("name"): t for t in old_file.get("tools", [])}
    found, used_by = {}, {}
    for role, adapter in (ns.get("services") or {}).items():
        if adapter is not None:
            found.setdefault(role, role)
    for f in ns.get("factories") or []:
        eff = _effective(ctx, f, notes)
        for tname, tool in ((eff or {}).get("tools") or {}).items():
            key = tool_key(tool)
            if key:
                found.setdefault(key, tool.get("role"))
                used_by.setdefault(key, []).append(f"{f}:{tname}")
    out = []
    for name in sorted(found):
        old = prev.get(name, {})
        entry = {"name": name}
        if found[name]:
            entry["role"] = found[name]
        if used_by.get(name):
            entry["used_by"] = sorted(used_by[name])
        entry.update({k: old.get(k) for k in ("last_success_at", "last_error_at", "last_error")})
        out.append(entry)
    return {"tools": out, **{k: old_file[k] for k in TOOLS_KEPT if k in old_file}, **_alert_lines(ctx, ns)}


# --------------------------------------------------------------------------
# agents.json
# --------------------------------------------------------------------------

def check_agents(agents) -> list[dict]:
    findings, seen = [], set()
    for i, a in enumerate(agents):
        role = a.get("role")
        if role in seen:
            findings.append({"part": "agents", "what": role, "problem": "role listed twice"})
        seen.add(role)
        for f in ("role", "kind", "factory", "thread", "model", "standing", "state", "last_seen"):
            if f not in a:
                findings.append({"part": "agents", "what": role or f"entry {i}", "problem": f"missing {f}"})
        if a.get("kind") in records.LONG_RUNNING and not a.get("lead_number"):
            findings.append({"part": "agents", "what": role, "problem": "long-running role without a lead number"})
    return findings


def _save_agents(ctx, agents):
    return records.write_json_if_changed(_status_dir(ctx) / "agents.json", {"agents": agents}, ctx)


SETTABLE_KINDS = ("lead", "worker", "reviewer", "steward", "validator")
# The route word for a role reached by the coordinator route rather than a thread of its own
# (the orchestrator has none); agents message it with message_coordinator.
COORDINATOR_ROUTE = "coordinator"
# Kinds that each run in a thread of its own, so the route word is refused for them (the steward
# is a standing thread). Existing rows are left as they are.
OWN_THREAD_KINDS = ("lead", "worker", "reviewer", "validator", "steward")


def agents_set(ctx, role, thread, model, factory=None, kind=None, area=None, deadline=None):
    _orchestrator(ctx)
    if deadline is not None:
        try:
            records.parse_time(deadline)
        except NsError:
            raise UsageError(f"--deadline is an ISO time, not {deadline!r}") from None
    ids.check_role(role)
    if factory is not None:
        records.check_name(factory, "factory")
    if area is not None:
        records.check_name(area, "area")
    if kind is not None and kind not in SETTABLE_KINDS:
        raise UsageError(f"--kind is one of {', '.join(SETTABLE_KINDS)}")
    if role in records.NAMED_KINDS and kind not in (None, role):
        raise UsageError(f"the {role} role is always kind {role}")
    if kind in records.NAMED_KINDS and role != kind:
        raise UsageError(f"only the role named {kind} is kind {kind}")
    if thread != COORDINATOR_ROUTE and not re.match(r"^cmsg_[A-Za-z0-9]+$", thread or ""):
        raise UsageError(f"not a thread id or {COORDINATOR_ROUTE!r}: {thread!r}")
    agents = records.load_agents(ctx.root, include_ended=True)
    entry = next((a for a in agents if a.get("role") == role), None)
    if entry is not None and entry.get("state") == records.ENDED:
        # An ended agent stays ended; a new start under its role would hide the earlier start from the day's count.
        raise Refused(f"{role} has ended; start the new agent under a new role name, "
                      f"or `agents remove {role}` once its start no longer counts")
    kind = (role if role in records.NAMED_KINDS else None) or kind or (entry or {}).get("kind") or (
        role if role in SETTABLE_KINDS else None)
    if kind not in records.GENERIC_KINDS or (kind in records.NAMED_KINDS and kind != role):
        raise UsageError(f"give --kind for {role} (one of {', '.join(k for k in SETTABLE_KINDS if k != 'steward')})")
    if thread == COORDINATOR_ROUTE and kind in OWN_THREAD_KINDS:
        raise Refused(f"{role} is a {kind}, which runs in a thread of its own: give its thread id, not "
                      f"{COORDINATOR_ROUTE!r} (actions.md, \"Answers\")")
    if deadline is not None and kind in records.LONG_RUNNING:
        raise UsageError(f"{role} is a {kind}: only a transitory agent (worker, reviewer, validator) has a deadline")
    now = records.now_iso(ctx)
    if entry is None:
        entry = {"role": role, "started_at": now}
        agents.append(entry)
    elif entry.get("thread") != thread:
        entry["started_at"] = now
    entry.update({
        "kind": kind,
        "factory": factory if factory is not None else entry.get("factory"),
        **({"area": area} if area is not None else {}),
        "thread": thread,
        "model": model,
        "standing": kind in records.LONG_RUNNING,
        "state": "running",
        "last_seen": now,
    })
    if kind in records.LONG_RUNNING:
        entry["lead_number"] = entry.get("lead_number") or 1
        entry.pop("deadline", None)
    else:
        entry.pop("lead_number", None)
        if deadline is not None:  # without the flag, a stored deadline stays
            entry["deadline"] = deadline
    _save_agents(ctx, agents)
    return {"role": role, "thread": thread, "lead_number": entry.get("lead_number")}


def agents_raise_lead(ctx, role, from_n):
    _orchestrator(ctx)
    agents = records.load_agents(ctx.root, include_ended=True)
    entry = next((a for a in agents if a.get("role") == role), None)
    if entry is None:
        raise NotFound(f"no agent {role} in status/agents.json")
    if entry.get("state") == records.ENDED:
        raise Refused(f"{role} has ended; an ended lead gets no new lead number")
    if entry.get("kind") not in records.LONG_RUNNING:
        raise UsageError(f"{role} is a {entry.get('kind')}: only long-running roles have lead numbers")
    if int(entry.get("lead_number") or 0) != int(from_n):
        raise Refused(f"{role}'s lead number is {entry.get('lead_number')}, not {from_n}")
    entry["lead_number"] = int(from_n) + 1
    _save_agents(ctx, agents)
    return {"role": role, "lead_number": entry["lead_number"]}


def agents_end(ctx, role, allow_named=False):
    """Mark an agent ended: its entry stays (its start still counts toward the day), state archived.

    ``allow_named`` is passed only by /factory remove's apply step, which ends the steward."""
    _orchestrator(ctx)
    agents = records.load_agents(ctx.root, include_ended=True)
    entry = next((a for a in agents if a.get("role") == role), None)
    if entry is None:
        raise NotFound(f"no agent {role} in status/agents.json")
    if role in records.NAMED_KINDS and not (allow_named and role == "steward"):
        raise Refused(f"the {role} doesn't end; a new thread takes the role with `agents set`")
    if entry.get("state") != records.ENDED:
        entry["state"], entry["ended_at"] = records.ENDED, records.now_iso(ctx)
        _save_agents(ctx, agents)
    return {"role": role, "state": entry["state"], "ended_at": entry.get("ended_at")}


def agents_remove(ctx, role):
    _orchestrator(ctx)
    agents = records.load_agents(ctx.root, include_ended=True)
    kept = [a for a in agents if a.get("role") != role]
    if len(kept) == len(agents):
        raise NotFound(f"no agent {role} in status/agents.json")
    _save_agents(ctx, kept)
    return {"role": role}


def tool_result(ctx, name, ok, error=None, factory=None):
    """Record one use of a tool: success, or the error kind and a short reason.

    ``name`` is a tools.json key (a service role or ``connector:<name>``), or with
    ``factory`` that factory's tool name, which is looked up to its key.
    """
    _orchestrator(ctx)
    if factory is not None:
        records.check_name(factory, "factory")
        notes: list[str] = []
        tool = ((_effective(ctx, factory, notes) or {}).get("tools") or {}).get(name)
        if tool_key(tool) is None:
            raise NotFound(f"factory {factory} has no tool {name!r}" + (f" ({notes[0]})" if notes else ""))
        name = tool_key(tool)
    path = _status_dir(ctx) / "tools.json"
    data = records.read_json(path, {"tools": []}) or {"tools": []}
    entry = next((t for t in data.get("tools", []) if t.get("name") == name), None)
    if entry is None:
        raise NotFound(f"no tool {name!r} in status/tools.json; rebuild it after the change that added it")
    now = records.now_iso(ctx)
    if ok:
        entry["last_success_at"] = now
    else:
        text = " ".join(str(error or "").split())[:200]
        if not text:
            raise UsageError("--error needs a short reason")
        entry["last_error_at"], entry["last_error"] = now, text
    wrote = records.write_json_if_changed(path, {"tools": data["tools"], **{k: data[k] for k in TOOLS_KEPT if k in data}},
                                          ctx)
    return {"name": name, "written": wrote}


# --------------------------------------------------------------------------
# status rebuild and status write
# --------------------------------------------------------------------------

def build_page(ctx, notes) -> dict:
    """status/page.json for the control page (nslib.page). An unreadable file is a note, never a finding."""
    from . import page
    ns = _nightshift(ctx)
    return page.build(ctx, ns, _requests(ctx, []), notes)


def _generator(part):
    from . import flow, releases
    return {"flow": flow, "releases": releases}[part]


def flow_cli(argv, ctx) -> dict:
    """``ns.py flow``: write status/flow.json when its content changed and print it (nslib.flow)."""
    if argv:
        raise UsageError("flow takes no arguments")
    return _generator("flow").write(ctx)


def rebuild(ctx, only=None):
    _orchestrator(ctx)
    parts = only or list(PARTS)
    for p in parts:
        if p not in PARTS:
            raise UsageError(f"unknown status part {p!r}; parts: {', '.join(PARTS)}")
    written, unchanged, notes, findings, numbered = [], [], [], [], []
    for part in PARTS:
        if part not in parts:
            continue
        path = _status_dir(ctx) / f"{part}.json"
        if part == "agents":
            findings += check_agents(records.load_agents(ctx.root, include_ended=True))
            continue
        if part in ("flow", "releases"):  # each writes its own file, only when its content changed
            out = _generator(part).write(ctx)
            (written if "written" in out else unchanged).append(records.rel(ctx, path))
            numbered += out.get("numbered") or []
            continue
        data = {"waiting": lambda: build_waiting(ctx, notes, findings),
                "schedules": lambda: build_schedules(ctx, notes, findings),
                "tools": lambda: build_tools(ctx, notes),
                "page": lambda: build_page(ctx, notes)}[part]()
        (written if records.write_json_if_changed(path, data, ctx) else unchanged).append(records.rel(ctx, path))
    result = {"written": written, "unchanged": unchanged}
    if numbered:
        result["numbered"] = numbered
    if notes:
        result["notes"] = sorted(set(notes))
    if findings:
        err = CheckFailed(f"{len(findings)} finding(s) while rebuilding status")
        err.result = {**result, "findings": findings}
        raise err
    return result


def _load_status_body(from_path, sets):
    fields = {}
    if from_path:
        text = sys.stdin.read() if from_path == "-" else _read_text(from_path)
        if text.lstrip().startswith("{"):
            try:
                fields = json.loads(text)
            except ValueError as exc:
                raise UsageError(f"{from_path}: not valid JSON: {exc}") from None
        else:
            fm, _ = records.split_front_matter(text)
            fields = fm if fm else (records.parse_yaml(text) or {})
        if not isinstance(fields, dict):
            raise UsageError("a status file is one object")
    fields.update(records.parse_sets(sets))
    return fields


def _read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise NotFound(f"no such file: {path}") from None


def unconfirmed_writes(ctx, factory) -> int | None:
    """How many of the factory's tasks have a last change no second session has read back yet, from its task
    store's ``list``; None for a store that confirms nothing, or one that can't be read now."""
    from . import adapters
    try:
        module = adapters.resolve(ctx, "task_store", factory)[3]
        if "confirm" not in getattr(module, "ON_TOP", ()):
            return None
        return sum(t.get("confirmed") is False for t in module.cli(["list", "--factory", factory], ctx)["tasks"])
    except (NsError, OSError):
        return None


READINGS_MAX = 24


def with_host_reading(ctx, factory, area, readings, target=None) -> list:
    """The readings with one more: the host target's live deploy and its check, read through the relay's
    status route (nslib/host.py). Added after the given readings, else after the file's own; newest 24 kept."""
    from . import host
    if readings is None:
        name = f"status-{area}.json" if area else "status.json"
        readings = (records.read_json(Path(ctx.root) / "factories" / factory / name, {}) or {}).get("readings")
    if not isinstance(readings, list):
        readings = []
    return (readings + [host.reading(ctx, factory, target)])[-READINGS_MAX:]


def write_factory_status(ctx, factory, lead_number, fields, area=None):
    """A lead writes its own factory's (or area's) status file."""
    records.need_role(ctx)
    records.check_name(factory, "factory")
    if area is not None:
        records.check_name(area, "area")
    agent = records.find_agent(ctx.root, ctx.role)
    if not agent or agent.get("kind") != "lead" or agent.get("factory") != factory:
        raise Refused(f"{ctx.role}: only the lead of factory {factory!r} writes its status")
    if agent.get("area") != area:
        raise Refused(f"{ctx.role} leads area {agent.get('area')!r}, not {area!r}")
    if int(agent.get("lead_number") or 0) != int(lead_number):
        raise Refused(f"stale lead number {lead_number} for {ctx.role}: the current one is {agent.get('lead_number')}")
    data = {k: v for k, v in fields.items() if k not in ("skill", "written_at", "unconfirmed_writes")}
    waiting = unconfirmed_writes(ctx, factory)
    if waiting is not None:
        data["unconfirmed_writes"] = waiting
    data.update({"factory": factory, "lead_number": int(lead_number)})
    if area:
        data["area"] = area
    records._check_fields("status", "status", {"skill": "0.0.0", "written_at": "x", **data})
    name = f"status-{area}.json" if area else "status.json"
    path = Path(ctx.root) / "factories" / factory / name
    wrote = records.write_json_if_changed(path, data, ctx)
    return {"path": records.rel(ctx, path), "written": wrote}


def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("status needs a subcommand: rebuild, write, tool-result")
    sub, rest = argv[0], argv[1:]
    if sub == "rebuild":
        p = records._parser("status rebuild")
        p.add_argument("--only")
        a = records._parse(p, rest)
        only = [x.strip() for x in a.only.split(",") if x.strip()] if a.only else None
        return rebuild(ctx, only)
    if sub == "tool-result":
        p = records._parser("status tool-result")
        p.add_argument("name")
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument("--ok", action="store_true")
        g.add_argument("--error")
        p.add_argument("--factory")
        a = records._parse(p, rest)
        return tool_result(ctx, a.name, a.ok, a.error, a.factory)
    if sub == "write":
        p = records._parser("status write")
        p.add_argument("--factory", required=True)
        p.add_argument("--area")
        p.add_argument("--lead-number", type=int, required=True)
        p.add_argument("--from", dest="from_path")
        p.add_argument("--set", action="append", default=[])
        p.add_argument("--host", action="store_true")
        p.add_argument("--target")
        a = records._parse(p, rest)
        fields = _load_status_body(a.from_path, a.set)
        if a.host:
            fields["readings"] = with_host_reading(ctx, a.factory, a.area, fields.get("readings"), a.target)
        return write_factory_status(ctx, a.factory, a.lead_number, fields, a.area)
    raise UsageError(f"unknown subcommand: status {sub}")


def agents_cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("agents needs a subcommand: set, raise-lead, end, remove")
    sub, rest = argv[0], argv[1:]
    if sub == "set":
        p = records._parser("agents set")
        p.add_argument("role")
        p.add_argument("--thread", required=True)
        p.add_argument("--model", required=True)
        p.add_argument("--factory")
        p.add_argument("--kind")
        p.add_argument("--area")
        p.add_argument("--deadline")
        a = records._parse(p, rest)
        return agents_set(ctx, a.role, a.thread, a.model, a.factory, a.kind, a.area, a.deadline)
    if sub == "raise-lead":
        p = records._parser("agents raise-lead")
        p.add_argument("role")
        p.add_argument("--from", dest="from_n", type=int, required=True)
        a = records._parse(p, rest)
        return agents_raise_lead(ctx, a.role, a.from_n)
    if sub == "end":
        if len(rest) != 1:
            raise UsageError("agents end needs one role")
        return agents_end(ctx, rest[0])
    if sub == "remove":
        if len(rest) != 1:
            raise UsageError("agents remove needs one role")
        return agents_remove(ctx, rest[0])
    raise UsageError(f"unknown subcommand: agents {sub}")
