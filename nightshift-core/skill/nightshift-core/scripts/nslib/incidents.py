"""ns.py incident open|add|close: the one incident file per key (S14; plan incidents, T3).

An outage reaches a factory as one event intake item (``triage take`` files it, with its
``incident_key``). The lead that takes it opens the incident, ``factories/<name>/incidents/<key>.md``
(docs/formats.md, "Incidents"), which also records the item as ``taken`` in the lead's own status file.
While it is open the lead adds still-down repeats and saved logs, by reference only; it closes it
naming the outcome. The file holds ids, enums, times and sources, never free outside text (P11).

Only the factory's lead writes it, with its current lead number; ``record write`` refuses the kind. A
second open of the same key is refused (exit 3): one key, one incident, one fix.
"""

from __future__ import annotations

import json
import os
import re
import secrets as _secrets
from pathlib import Path

from . import NotFound, Refused, UsageError, hashing, records
from . import status as status_mod

KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")  # the relay's key id (relay-event.json, ref)
OUTCOMES = ("recovered", "rolled-back", "fixed-by-pr")
OUTCOME_SOURCE = {"fixed-by-pr": "pr", "rolled-back": "ledger"}  # the evidence each outcome must cite


def path_of(root, factory: str, key: str) -> Path:
    return Path(root) / "factories" / factory / "incidents" / f"{records.incident_file_name(key)}.md"


def _key(key: str) -> str:
    if not KEY_RE.match(str(key or "")):
        raise UsageError(f"an incident key is the relay's key id (letters, digits and . _ : -), not {key!r}")
    return str(key)


def _lead(ctx, factory: str, lead_number) -> dict:
    """The caller must be the factory's lead with its current lead number."""
    records.need_role(ctx)
    records.check_name(factory, "factory")
    agent = records.find_agent(ctx.root, ctx.role)
    if not agent or agent.get("kind") != "lead" or agent.get("factory") != factory:
        raise Refused(f"{ctx.role}: only the lead of factory {factory!r} (in status/agents.json) writes its incidents")
    records.check_lead_number(ctx, lead_number)
    return agent


def _event_intake(root, factory: str, intake_id: str, key: str) -> dict:
    """The event intake item for the key, which the lead takes."""
    records.check_id(intake_id, "intake id")
    p = Path(root) / "factories" / factory / "intake" / f"{intake_id}.md"
    if not p.is_file():
        raise NotFound(f"no intake item {intake_id} in factory {factory}")
    fields, _ = records.read(p)
    if fields.get("kind") != "event":
        raise Refused(f"intake {intake_id} is a {fields.get('kind')!r} item, not an event")
    if fields.get("incident_key") != key:
        raise Refused(f"intake {intake_id} is for key {fields.get('incident_key')!r}, not {key!r}")
    return fields


def _status_file(root, factory: str, agent: dict) -> Path:
    area = agent.get("area")
    return Path(root) / "factories" / factory / (f"status-{area}.json" if area else "status.json")


def _read(root, factory: str, key: str) -> tuple[Path, dict, str]:
    p = path_of(root, factory, key)
    if not p.is_file():
        raise NotFound(f"no incident {key} in factory {factory}")
    fields, body = records.read(p)
    return p, fields, body


def _append(path: Path, data: dict, body: str) -> str:
    """Save an entry added to the incident, as ``record append`` does for a run record: the file only gains
    entries (an event, or the close fields set once), checked against its schema first; nothing old is
    edited or removed."""
    records._check_fields("incident", "incident", data)
    text = records.join_front_matter(data, body)
    tmp = path.with_name(f".{path.name}.{_secrets.token_hex(4)}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return hashing.digest(text)


def open_incident(ctx, factory: str, key: str, intake_id: str, lead_number) -> dict:
    """``incident open``: write the incident for the key, then record the intake item as taken."""
    key = _key(key)
    agent = _lead(ctx, factory, lead_number)
    root = Path(ctx.root)
    intake = _event_intake(root, factory, intake_id, key)
    status_path = _status_file(root, factory, agent)
    if not status_path.is_file():
        raise NotFound(f"{records.rel(ctx, status_path)} doesn't exist yet: write your status first (status write)")
    if path_of(root, factory, key).exists():
        raise Refused(f"incident {key} is already open in factory {factory}: one key, one incident")
    now = records.now_iso(ctx)
    test = (intake.get("fields") or {}).get("test") is True
    out = records.write_record(ctx, "incident", {
        "id": key, "intake": intake_id, "severity": intake.get("severity"), "test": test, "state": "open",
        "opened_at": now, "events": []}, factory=factory, lead_number=lead_number)
    st = json.loads(status_path.read_text(encoding="utf-8"))
    taken = [t for t in st.get("taken") or [] if isinstance(t, dict)]
    if not any(t.get("intake") == intake_id for t in taken):
        taken.append({"intake": intake_id, "decision": "taken", "at": now})
    st["taken"] = taken
    status_mod.write_factory_status(ctx, factory, lead_number, st, agent.get("area"))
    return {"incident": key, "path": out["path"], "intake": intake_id, "taken": True,
            "status": records.rel(ctx, status_path)}


def add(ctx, factory: str, key: str, lead_number, still_down: bool = False, repeat=None, logs=None) -> dict:
    """``incident add``: a still-down repeat, or saved logs by reference."""
    from .ledger import parse_source
    key = _key(key)
    _lead(ctx, factory, lead_number)
    if still_down == (logs is not None):
        raise UsageError("incident add takes one of --still-down or --logs SOURCE")
    path, fields, body = _read(ctx.root, factory, key)
    if fields.get("state") != "open":
        raise Refused(f"incident {key} is closed: nothing is added to it")
    entry = {"at": records.now_iso(ctx), "kind": "still-down" if still_down else "logs"}
    if still_down:
        if repeat is not None:
            entry["repeat"] = int(repeat)
    else:
        if repeat is not None:
            raise UsageError("--repeat goes with --still-down")
        src = parse_source(logs)
        if src["kind"] in ("card", "message"):
            raise UsageError("logs are saved somewhere and cited by reference: a file, a ledger event or a url")
        entry["source"] = src
    data = {**fields, "events": [*(fields.get("events") or []), entry]}
    digest = _append(path, data, body)
    return {"incident": key, "path": records.rel(ctx, path), "added": entry, "events": len(data["events"]),
            "hash": digest}


def close(ctx, factory: str, key: str, lead_number, outcome: str, source=None) -> dict:
    """``incident close``: name the outcome, with its evidence where the outcome has one."""
    from .ledger import parse_source
    key = _key(key)
    _lead(ctx, factory, lead_number)
    if outcome not in OUTCOMES:
        raise UsageError(f"an outcome is one of {', '.join(OUTCOMES)}, not {outcome!r}")
    path, fields, body = _read(ctx.root, factory, key)
    if fields.get("state") != "open":
        raise Refused(f"incident {key} is already closed")
    src = parse_source(source) if source is not None else None
    want = OUTCOME_SOURCE.get(outcome)
    if want and (src is None or src["kind"] != want):
        raise UsageError(f"{outcome} cites its evidence as a {want} source (--source {want}:...)")
    data = {**fields, "state": "closed", "closed_at": records.now_iso(ctx), "outcome": outcome}
    if src is not None:
        data["outcome_source"] = src
    digest = _append(path, data, body)
    return {"incident": key, "path": records.rel(ctx, path), "outcome": outcome, "closed_at": data["closed_at"],
            "hash": digest}


def cli(argv, ctx) -> dict:
    """``incident open|add|close --factory F --key K --lead-number N ...``."""
    sub = argv[0] if argv else ""
    if sub not in ("open", "add", "close"):
        raise UsageError("incident needs a subcommand: open, add, close")
    p = records._parser(f"incident {sub}")
    p.add_argument("--factory", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--lead-number", type=int)
    if sub == "open":
        p.add_argument("--intake", required=True)
    elif sub == "add":
        p.add_argument("--still-down", action="store_true")
        p.add_argument("--repeat", type=int)
        p.add_argument("--logs")
    else:
        p.add_argument("--outcome", required=True)
        p.add_argument("--source")
    a = records._parse(p, argv[1:])
    if sub == "open":
        return open_incident(ctx, a.factory, a.key, a.intake, a.lead_number)
    if sub == "add":
        return add(ctx, a.factory, a.key, a.lead_number, a.still_down, a.repeat, a.logs)
    return close(ctx, a.factory, a.key, a.lead_number, a.outcome, a.source)
