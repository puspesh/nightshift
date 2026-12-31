"""``ns.py calendar``: any calendar through one set of commands (docs/adapters.md, "calendar").

``calendar list|get|add|update|cancel --factory F --tool T ...`` resolves the factory's tool T to
the calendar role and its adapter (the tool's ``adapter``, else ``services.calendar`` in
nightshift.yaml), checks who may do what, and only then calls the adapter. The rules (calendar
plan, decisions D2 and D3):

- A calendar is a place in the factory's scope (``scope: {T: ["Content calendar"]}``). A calendar
  the factory's scope doesn't hold is refused (exit 3).
- Any role of that factory (its ``factory`` in status/agents.json) reads; a role of another
  factory, or one not in agents.json, is refused (exit 3).
- Only the lead of the area whose scope holds the calendar writes (one writer, D3); with no areas,
  the factory's lead. Any other writer is refused (exit 3).
- A calendar whose adapter says ``shared: true`` is seen or changed by people outside the project:
  its writes wait for an effect type of their own, so every write to it is refused (exit 3) and
  reads work (D2).

``folder(name)`` is the one folder rule, used by the files adapter and the validator.
"""

from __future__ import annotations

import fnmatch
import re

from . import NotEnabled, NotFound, Refused, UsageError, adapters, records

ROLE = "calendar"
WRITES = ("add", "update", "cancel")
STATUSES = ("planned", "confirmed", "done", "cancelled")
DATE_RE = records.common_pattern("date")
TIME_RE = records.common_pattern("timestamp")


def folder(name: str) -> str:
    """A calendar's folder: lowercased, each run of characters other than a-z and 0-9 one hyphen,
    hyphens trimmed from the ends ("Content calendar" -> ``content-calendar``)."""
    out = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")
    if not out:
        raise UsageError(f"calendar name {name!r} has no letters or digits to make a folder from")
    return out


def check_when(value, what: str):
    """A date (yyyy-mm-dd) or a timestamp with its offset, as the entry schema takes it."""
    if not isinstance(value, str) or not (DATE_RE.match(value) or TIME_RE.match(value)):
        raise UsageError(f"{what} is a date (yyyy-mm-dd) or a timestamp with its offset, not {value!r}")
    return value


# --------------------------------------------------------------------------
# Who may do what


def _effective(ctx, factory: str) -> dict:
    from . import effective
    return effective.cli(["effective", "--factory", factory], ctx).get("effective") or {}


def _tool(eff: dict, factory: str, tool: str) -> dict:
    t = (eff.get("tools") or {}).get(tool)
    if not isinstance(t, dict):
        raise NotFound(f"{factory} has no tool {tool!r}")
    if t.get("role") != ROLE:
        raise UsageError(f"tool {tool!r} of {factory} is a {t.get('role') or t.get('connector')!r}, not a calendar")
    return t


def _holds(scope: dict, tool: str, calendar: str) -> bool:
    return any(fnmatch.fnmatchcase(calendar, pat) for pat in ((scope or {}).get(tool) or []))


def _area(eff: dict, tool: str, calendar: str) -> str | None:
    """The area whose scope holds the calendar, or None when the factory has no areas."""
    areas = eff.get("areas") or []
    for a in areas:
        if _holds(a.get("scope"), tool, calendar):
            return a.get("name")
    if areas:
        raise Refused(f"no area of the factory holds calendar {calendar!r}, so it has no writer")
    return None


def check(ctx, factory: str, tool: str, calendar: str, write: bool, shared: bool) -> None:
    """Refuse (exit 3) anything the calendar rules don't allow."""
    role = records.need_role(ctx)
    eff = _effective(ctx, factory)
    if not _holds(eff.get("scope"), tool, calendar):
        raise Refused(f"calendar {calendar!r} isn't in {factory}'s scope for tool {tool!r}")
    agent = records.find_agent(ctx.root, role)
    if not agent or agent.get("factory") != factory:
        raise Refused(f"{role} is not a role of {factory}; only {factory}'s roles use its calendars")
    if not write:
        return
    if shared:
        raise Refused(f"calendar {calendar!r} is shared with people outside the project: its writes wait for "
                      "an effect type of their own (docs/adapters.md, \"calendar\"), so only reads work")
    area = _area(eff, tool, calendar)
    if agent.get("kind") != "lead" or (area is not None and agent.get("area") != area):
        holder = f"the lead of area {area}" if area else f"{factory}'s lead"
        raise Refused(f"only {holder} writes calendar {calendar!r}; {role} may read it")


# --------------------------------------------------------------------------
# Commands


def _adapter(ctx, tool_entry: dict):
    name = tool_entry.get("adapter") or adapters.name_for(ctx, ROLE)
    where = adapters.find(ROLE, records.check_name(name, "adapter"))
    man = adapters.manifest(where)
    return man, adapters.load(where)


def _parser(sub):
    p = records._parser(f"calendar {sub}")
    p.add_argument("--factory", required=True)
    p.add_argument("--tool", required=True)
    return p


def cli(argv, ctx) -> dict:
    if not argv or argv[0] not in ("list", "get", *WRITES):
        raise UsageError("calendar needs a subcommand: list, get, add, update, cancel")
    sub, rest = argv[0], argv[1:]
    p = _parser(sub)
    if sub == "list":
        p.add_argument("--calendar", required=True)
        p.add_argument("--from", dest="start", required=True)
        p.add_argument("--to", dest="end", required=True)
    elif sub == "add":
        p.add_argument("--calendar", required=True)
        p.add_argument("--title", required=True)
        p.add_argument("--start", required=True)
        p.add_argument("--end")
        p.add_argument("--status", default="planned")
        p.add_argument("--ref", action="append", default=[])
        p.add_argument("--notes")
    elif sub == "update":
        p.add_argument("id")
        p.add_argument("--title")
        p.add_argument("--start")
        p.add_argument("--end")
        p.add_argument("--status")
        p.add_argument("--ref", action="append")
        p.add_argument("--notes")
    elif sub == "cancel":
        p.add_argument("id")
        p.add_argument("--reason", required=True)
    else:
        p.add_argument("id")
    a = records._parse(p, rest)
    factory = records.check_name(a.factory, "factory")
    tool = records.check_name(a.tool, "tool")
    entry_tool = _tool(_effective(ctx, factory), factory, tool)
    man, module = _adapter(ctx, entry_tool)
    if not adapters.has_operation(man, sub):
        raise NotEnabled(f"calendar adapter {man.get('adapter')!r} has no {sub} operation")
    shared = bool((man.get("capabilities") or {}).get("shared"))
    store = module.Calendar(ctx)
    write = sub in WRITES

    if sub in ("list", "add"):
        calendar = a.calendar
    else:
        records.check_id(a.id, "entry id")
        calendar = store.get(factory, a.id)["calendar"]
    check(ctx, factory, tool, calendar, write, shared)

    if sub == "list":
        check_when(a.start, "--from")
        check_when(a.end, "--to")
        return {"entries": store.list(factory, calendar, a.start[:10], a.end[:10])}
    if sub == "get":
        return {"entry": store.get(factory, a.id)}
    if sub == "add":
        fields = {"calendar": calendar, "title": a.title, "start": a.start, "end": a.end,
                  "status": a.status, "refs": a.ref, "notes": a.notes}
        return store.add(factory, _checked(fields))
    if sub == "update":
        fields = {k: v for k, v in (("title", a.title), ("start", a.start), ("end", a.end),
                                    ("status", a.status), ("refs", a.ref), ("notes", a.notes)) if v is not None}
        if not fields:
            raise UsageError("calendar update needs at least one of --title, --start, --end, --status, --ref, --notes")
        return {"entry": store.update(factory, a.id, _checked(fields))}
    return {"entry": store.cancel(factory, a.id, a.reason)}


def _checked(fields: dict) -> dict:
    if "title" in fields and not str(fields["title"]).strip():
        raise UsageError("--title is empty")
    if "start" in fields:
        check_when(fields["start"], "--start")
    if fields.get("end") is not None:
        check_when(fields["end"], "--end")
    if "status" in fields and fields["status"] not in STATUSES:
        raise UsageError(f"--status is one of {', '.join(STATUSES)}")
    return fields
