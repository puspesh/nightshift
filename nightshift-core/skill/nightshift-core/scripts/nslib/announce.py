"""Announcements: send, list, ack, due, resent, end (docs/cli.md, "announce").

An announcement tells every agent in an audience something for a while. The
record is written once by the orchestrator under ``announcements/<id>/``;
sending, resending and ending are ``announcement`` ledger events, and each
reading thread writes one ack file, ``acks/<thread>.md``. Nothing here is
ever edited or overwritten.

Freezes (``holds``) are enforced by ``effect intent``, not here; ``send``
only checks that each held type is one the effect registry knows.

Library (used by effects.py, status.py and the steward):
- load(root, aid) -> the record's fields, or NotFound
- all_announcements(root) -> every record, each with ``state`` at a time
- is_active(root, ann, now), is_for(ann, agent)
- ack_name(agent): the ack file name for an agents.json entry
"""

from __future__ import annotations

import re
from datetime import timedelta, timezone
from pathlib import Path

from . import CheckFailed, NotFound, Refused, UsageError, hashing, ids, ledger, records
from .status import COORDINATOR_ROUTE

MAX_DAYS = 30
RESEND_AFTER = timedelta(minutes=15)
URGENCIES = ("urgent", "normal")
AUDIENCE_RE = re.compile(r"^(all|factory:(?P<factory>[a-z][a-z0-9]*(?:-[a-z0-9]+)*)"
                         r"|role:(?P<role>[a-z][a-z0-9]*(?:-[a-z0-9]+)*))$")
THREAD_RE = records.common_pattern("thread")  # a thread id, or the route word


# --------------------------------------------------------------------------
# Reading

def _dir(root) -> Path:
    return Path(root) / "announcements"


def _record_path(root, aid) -> Path:
    return _dir(root) / aid / "announcement.md"


def load(root, aid) -> dict:
    records.check_id(aid, "announcement id")
    p = _record_path(root, aid)
    if not p.is_file():
        raise NotFound(f"no announcement {aid}")
    fields, _ = records.read(p)
    return fields


def _events(root, aid=None) -> list[dict]:
    evs = ledger.events(root, kind="announcement")
    return [e for e in evs if aid is None or e.get("announcement") == aid]


def state(ann, events, now) -> str:
    """active, expired or ended, from the record and its ledger events."""
    if any(e.get("action") == "ended" for e in events):
        return "ended"
    if records.parse_time(ann["expires_at"]) <= now:
        return "expired"
    return "active"


def all_announcements(root, now) -> list[dict]:
    """Every record, newest first, each with ``state`` and ``events`` (its ledger events)."""
    base = _dir(root)
    if not base.is_dir():
        return []
    by_id: dict[str, list] = {}
    for e in _events(root):
        by_id.setdefault(e.get("announcement"), []).append(e)
    out = []
    for p in base.glob("*/announcement.md"):
        fields, _ = records.read(p)
        evs = by_id.get(fields.get("id"), [])
        out.append({**fields, "state": state(fields, evs, now), "events": evs})
    out.sort(key=lambda a: (str(a.get("sent_at")), str(a.get("id"))), reverse=True)
    return out


def is_active(root, ann, now) -> bool:
    return state(ann, _events(root, ann["id"]), now) == "active"


def is_for(ann, agent) -> bool:
    """Whether an announcement's audience covers an agents.json entry."""
    aud = str(ann.get("audience") or "")
    if aud == "all":
        return True
    kind, _, name = aud.partition(":")
    if kind == "factory":
        return agent.get("factory") == name
    if kind == "role":
        return agent.get("role") == name
    return False


def ack_name(agent) -> str:
    """The ack file name: the thread id, or the role name for a role with no thread id
    (none, or the coordinator route word), so two such roles never share a file."""
    thread = agent.get("thread")
    if thread in (None, "", COORDINATOR_ROUTE):
        return agent["role"]
    if not isinstance(thread, str) or not THREAD_RE.match(thread):
        raise CheckFailed(f"{agent['role']}'s thread in status/agents.json is not a thread id: {thread!r}")
    return thread


def bad_thread(agent) -> bool:
    """A thread value that is neither empty, a thread id nor the route word."""
    thread = agent.get("thread")
    if thread in (None, "", COORDINATOR_ROUTE):
        return False
    return not isinstance(thread, str) or not THREAD_RE.match(thread)


def _acks(root, aid) -> set[str]:
    d = _dir(root) / aid / "acks"
    return {p.stem for p in d.glob("*.md")} if d.is_dir() else set()


def _reach(root, ann) -> tuple[list[dict], list[str]]:
    """(live agents the announcement is for, roles skipped for a bad thread value).

    Live: not ended, with a thread or route, not the orchestrator (it sends, so it is never
    messaged about its own announcement). An entry whose thread is neither a thread id nor the
    route word is skipped and named, so the rest of the audience is still handled."""
    live, bad = [], []
    for a in records.load_agents(root):
        if not a.get("thread") or records.role_kind(root, a.get("role")) == "orchestrator" or not is_for(ann, a):
            continue
        if bad_thread(a):
            bad.append(a["role"])
        else:
            live.append(a)
    return live, bad


def _live(root, ann) -> list[dict]:
    return _reach(root, ann)[0]


# --------------------------------------------------------------------------
# Checks

def _orchestrator(ctx):
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "orchestrator":
        raise Refused(f"only the orchestrator runs {ctx.command or 'this'}")


def _agent(ctx, role):
    ids.check_role(role)
    a = records.find_agent(ctx.root, role)
    if a is None:
        raise NotFound(f"no agent {role} in status/agents.json")
    return a


def _factories(root) -> list[str]:
    p = Path(root) / "nightshift.yaml"
    data = records.parse_yaml(p.read_text(encoding="utf-8")) if p.is_file() else {}
    return [f for f in ((data or {}).get("factories") or []) if isinstance(f, str)]


def _known_effects(root) -> set[str]:
    """Effect types the registry knows: the core registry and every factory's effective one."""
    from . import effective
    known = set(effective.core_registry())
    for f in _factories(root):
        known |= set((effective.effective(root, f)[0].get("effects") or {}))
    return known


def _audience(ctx, value) -> str | None:
    """Check an audience; return its factory (or None)."""
    m = AUDIENCE_RE.match(value or "")
    if not m:
        raise UsageError(f"audience is all, factory:<name> or role:<role>, got {value!r}")
    if m["factory"] and m["factory"] not in _factories(ctx.root):
        raise NotFound(f"no factory {m['factory']} in nightshift.yaml")
    if m["role"]:
        _agent(ctx, m["role"])
    return m["factory"]


def _renewals(root, renews) -> int:
    """How many announcements a chain has renewed, counting the new one."""
    n, seen = 1, set()
    current = load(root, renews)
    while current.get("renews") and current["renews"] not in seen:
        seen.add(current["renews"])
        n += 1
        try:
            current = load(root, current["renews"])
        except NotFound:
            break
    return n


# --------------------------------------------------------------------------
# Commands

def send(ctx, *, audience, text, why, urgency, expires, holds=(), request=None, renews=None) -> dict:
    _orchestrator(ctx)
    if urgency not in URGENCIES:
        raise UsageError(f"--urgency is one of {', '.join(URGENCIES)}")
    for name, value in (("text", text), ("why", why)):
        if not (value or "").strip():
            raise UsageError(f"--{name} is empty")
    expires_at = records.parse_time(expires)
    holds = list(holds or [])
    for h in holds:
        records.check_name(h, "effect type")
    if len(set(holds)) != len(holds):
        raise UsageError("--holds names a type twice")
    if request is not None:
        records.check_id(request, "request id")
    if renews is not None:
        records.check_id(renews, "announcement id")
    factory = _audience(ctx, audience)
    if request is not None and records.find_by_id(ctx.root, request) is None:
        raise NotFound(f"no request {request}")
    renewals = _renewals(ctx.root, renews) if renews is not None else None
    if expires_at <= ctx.now:
        raise CheckFailed(f"--expires {expires} is not in the future")
    if expires_at > ctx.now + timedelta(days=MAX_DAYS):
        raise CheckFailed(f"--expires {expires} is more than {MAX_DAYS} days ahead")
    if holds:
        unknown = sorted(set(holds) - _known_effects(ctx.root))
        if unknown:
            err = CheckFailed(f"--holds names effect types the registry doesn't know: {', '.join(unknown)}")
            err.result = {"unknown": unknown}
            raise err

    fields = {"audience": audience, "text": text.strip(), "why": why.strip(), "urgency": urgency,
              "sent_at": records.now_iso(ctx),
              "expires_at": expires_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "request": request}
    if holds:
        fields["holds"] = holds
    if renews is not None:
        fields["renews"] = renews
    for _ in range(ids.NEW_ID_TRIES):
        data = records.stamp(fields, ctx, ids.new_id(ctx.role, now=ctx.now))
        _check(data, "announcement")
        path = _record_path(ctx.root, data["id"])
        text_out = records.join_front_matter(data)
        try:
            ids.write_new(path, text_out)
            break
        except FileExistsError:
            continue
    else:
        raise Refused(f"no free id for {ctx.role}")
    event = _event(ctx, data, "sent", factory, {"kind": "file", "id": records.rel(ctx, path)})
    result = {"id": data["id"], "path": records.rel(ctx, path), "event": event,
              "threads": [{"role": a["role"], "thread": a["thread"]} for a in _live(ctx.root, data)]}
    if renewals is not None:
        result["renewals"] = renewals
    return result


def _check(data, schema):
    missing = records.missing_fields(schema, data)
    invalid = records.bad_values(schema, data)
    if missing or invalid:
        raise UsageError(f"{schema} misses {missing} or has values not allowed: {invalid}")


def _event(ctx, ann, action, factory, source) -> str:
    path = _record_path(ctx.root, ann["id"])
    eid, _ = ledger.append(ctx, "announcement", factory=factory, source=source,
                           hash=hashing.digest_file(path),
                           fields={"action": action, "announcement": ann["id"]})
    return eid


def _factory_of(ann):
    m = AUDIENCE_RE.match(str(ann.get("audience") or ""))
    return m["factory"] if m else None


def list_for(ctx, role=None, include_all=False) -> dict:
    role = role or records.need_role(ctx)
    agent = _agent(ctx, role)
    bad = bad_thread(agent)
    name = None if bad else ack_name(agent)  # a bad thread value: whether it acked is unknown
    out = []
    for ann in all_announcements(ctx.root, ctx.now):
        if not is_for(ann, agent) or (ann["state"] != "active" and not include_all):
            continue
        acks = _acks(ctx.root, ann["id"])
        item = {"id": ann["id"], "audience": ann["audience"], "urgency": ann["urgency"],
                "text": ann["text"], "expires_at": ann["expires_at"], "holds": ann.get("holds") or [],
                "acked": None if bad else name in acks, "acks": len(acks)}
        if include_all:
            item["state"] = ann["state"]
        out.append(item)
    return {"announcements": out, "bad_thread": [role] if bad else []}


def ack(ctx, aid) -> dict:
    agent = _agent(ctx, records.need_role(ctx))
    load(ctx.root, aid)
    name = ack_name(agent)
    path = _dir(ctx.root) / aid / "acks" / f"{name}.md"
    data = records.stamp({"thread": name, "read_at": records.now_iso(ctx)}, ctx)
    _check(data, "ack")
    try:
        ids.write_new(path, records.join_front_matter(data))
        written = True
    except FileExistsError:
        written = False
    return {"path": records.rel(ctx, path), "written": written}


def due(ctx) -> dict:
    _orchestrator(ctx)
    resend, flags, skipped = [], [], set()
    for ann in all_announcements(ctx.root, ctx.now):
        if ann["state"] != "active" or ann.get("urgency") != "urgent":
            continue
        resent = [e for e in ann["events"] if e.get("action") == "resent"]
        if resent:
            since, bucket = records.parse_time(resent[-1]["written_at"]), flags
        else:
            since, bucket = records.parse_time(ann["sent_at"]), resend
        if ctx.now - since < RESEND_AFTER:
            continue
        acks = _acks(ctx.root, ann["id"])
        live, bad = _reach(ctx.root, ann)
        skipped.update(bad)
        for a in live:
            if ack_name(a) not in acks:
                bucket.append({"announcement": ann["id"], "role": a["role"], "thread": a["thread"]})
    return {"resend": resend, "flags": flags, "bad_thread": sorted(skipped)}


def _still_active(ctx, aid) -> dict:
    _orchestrator(ctx)
    ann = load(ctx.root, aid)
    st = state(ann, _events(ctx.root, aid), ctx.now)
    if st != "active":
        raise Refused(f"announcement {aid} is {st}")
    return ann


def resent(ctx, aid) -> dict:
    ann = _still_active(ctx, aid)
    src = {"kind": "file", "id": records.rel(ctx, _record_path(ctx.root, aid))}
    return {"event": _event(ctx, ann, "resent", _factory_of(ann), src)}


def end(ctx, aid, source) -> dict:
    _orchestrator(ctx)
    src = ledger.parse_source(source)
    ann = _still_active(ctx, aid)
    return {"event": _event(ctx, ann, "ended", _factory_of(ann), src)}


# --------------------------------------------------------------------------
# Command line

def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("announce needs a subcommand: send, list, ack, due, resent, end")
    sub, rest = argv[0], argv[1:]
    if sub == "send":
        p = records._parser("announce send")
        for flag in ("--audience", "--text", "--why", "--urgency", "--expires"):
            p.add_argument(flag, required=True)
        p.add_argument("--holds", action="append", default=[])
        p.add_argument("--request")
        p.add_argument("--renews")
        a = records._parse(p, rest)
        return send(ctx, audience=a.audience, text=a.text, why=a.why, urgency=a.urgency,
                    expires=a.expires, holds=a.holds, request=a.request, renews=a.renews)
    if sub == "list":
        p = records._parser("announce list")
        p.add_argument("--for", dest="role")
        p.add_argument("--all", action="store_true")
        a = records._parse(p, rest)
        return list_for(ctx, a.role, a.all)
    if sub == "ack":
        if len(rest) != 1:
            raise UsageError("usage: announce ack <id>")
        return ack(ctx, rest[0])
    if sub == "due":
        if rest:
            raise UsageError("announce due takes no arguments")
        return due(ctx)
    if sub == "resent":
        if len(rest) != 1:
            raise UsageError("usage: announce resent <id>")
        return resent(ctx, rest[0])
    if sub == "end":
        p = records._parser("announce end")
        p.add_argument("id")
        p.add_argument("--source", required=True)
        a = records._parse(p, rest)
        return end(ctx, a.id, a.source)
    raise UsageError(f"unknown subcommand: announce {sub}")
