"""Releases: status/releases.json, and a P-number for each release (docs/cli.md, "releases").

A release is an effect with a ``done`` or ``done-by-owner`` event in the last 48
hours whose registry entry has a ``release_kind`` other than ``none`` and whose
done evidence shows that this run was a release: a non-empty evidence field named
after the release kind, such as ``deploy: <deploy id>`` for a merge that deployed.
A merge into a repo that doesn't deploy records no such field, and is no release.

Each release new to the window is given the next P-number (``numbers.give_release``,
a ``numbered`` ledger event), so a release keeps its number across rebuilds and a
number is never reused. Only the orchestrator runs this, since it writes that event.

Library (wired into ns.py and status rebuild by status-generators T4):
- build(ctx) -> {"releases": [...], "numbered": [...]}: gives missing numbers, returns entries
- write(ctx) -> build's result plus ``written`` or ``unchanged``
- cli(argv, ctx)
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from . import NsError, Refused, UsageError, effective, effects, ledger, numbers, records

WINDOW = timedelta(hours=48)
SHORT_MAX = 28


def _orchestrator(ctx):
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "orchestrator":
        raise Refused(f"only the orchestrator runs {ctx.command or 'releases'}: it gives P-numbers")


def is_release(entry: dict, done: dict) -> bool:
    kind = entry.get("release_kind")
    if not kind or kind == "none":
        return False
    value = (done.get("evidence") or {}).get(kind)
    return value not in (None, "", [], {})


def _title(entry, effect_type, key_fields) -> str:
    summary = str(entry.get("summary") or effect_type).rstrip(". ")
    keys = ", ".join(f"{k} {v}" for k, v in key_fields.items())
    return f"{summary}: {keys}" if keys else summary


def _short(effect_type, key, key_fields) -> str:
    """The effect type and its key's main field: the key field named in the type's words, else the first."""
    words = effect_type.split("_")
    main = next((f for f in key if f in words), key[0] if key else None)
    text = f"{effect_type} {main} {key_fields.get(main)}" if main in key_fields else effect_type
    return text if len(text) <= SHORT_MAX else text[:SHORT_MAX - 1].rstrip() + "…"


def _check(state) -> dict:
    last = state["last_check"]
    if last is None:
        return {"state": "waiting", "next_check_at": None, "event": None}
    if last.get("kind") == "pending-check":
        return {"state": "waiting", "next_check_at": last.get("next_check_at"), "event": last["id"]}
    return {"state": last["kind"], "next_check_at": None, "event": last["id"]}


def _limits(ctx, entry, factory):
    """A host's declared capabilities, for a release through a host; else None."""
    if ((entry.get("through") or {}).get("role")) != "host":
        return None
    from . import adapters
    try:
        name = adapters.name_for(ctx, "host", factory)
        caps = adapters.manifest(adapters.find("host", name)).get("capabilities")
    except NsError:
        return None
    return dict(caps) if isinstance(caps, dict) and caps else None


def build(ctx) -> dict:
    _orchestrator(ctx)
    since = ctx.now - WINDOW
    rules = {}
    found = []
    for done in ledger.events(ctx.root, kind=numbers.DONE_KINDS):
        when = records.parse_time(done["written_at"])
        if when < since or when > ctx.now:
            continue
        state = effects.effect_state(ctx.root, done["effect_id"])
        intent = state["intent"]
        if state["result"] is None or state["result"]["id"] != done["id"]:
            continue
        factory = intent.get("factory")
        if factory not in rules:
            try:
                rules[factory] = effective.effective(ctx.root, factory)[0].get("effects") or {}
            except NsError:  # a factory since removed: its registry can't say what was a release
                rules[factory] = {}
        entry = rules[factory].get(intent.get("effect_type"))
        if not isinstance(entry, dict) or not is_release(entry, done):
            continue
        found.append((when, done, intent, state, entry))

    given = {e["for"]: n for n, e in numbers.scan(ctx.root)[0].items() if n.startswith("P-")}
    out, new = [], []
    for when, done, intent, state, entry in sorted(found, key=lambda t: (t[0], t[1]["id"])):
        eid = intent["id"]
        if eid not in given:
            given[eid], _ = numbers.give_release(ctx, eid)
            new.append(given[eid])
        key_fields = dict(intent.get("key_fields") or {})
        key = list(entry.get("key") or key_fields)
        item = {"number": given[eid], "effect": eid,
                "title": _title(entry, intent["effect_type"], key_fields),
                "short": _short(intent["effect_type"], key, key_fields),
                "kind": entry["release_kind"], "factory": intent.get("factory"),
                "done_at": done["written_at"]}
        if intent.get("approval"):
            item["approval"] = intent["approval"]
        else:
            item["auto_policy"] = intent.get("auto_policy")
        item.update({"check": _check(state), "undo": (entry.get("undo") or {}).get("text"),
                     "limits": _limits(ctx, entry, intent.get("factory")),
                     "incident": (str(key_fields["incident"]) if "incident" in key and key_fields.get("incident")
                                  is not None else None)})
        out.append(item)
    out.reverse()  # newest first
    return {"releases": out, "numbered": new}


def write(ctx) -> dict:
    result = build(ctx)
    path = Path(ctx.root) / "status" / "releases.json"
    written = records.write_json_if_changed(path, {"role": ctx.role, "releases": result["releases"]}, ctx)
    return {**result, "written" if written else "unchanged": records.rel(ctx, path)}


def cli(argv, ctx) -> dict:
    if argv:
        raise UsageError("releases takes no arguments")
    return write(ctx)
