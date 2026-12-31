"""Calendar files: the core's calendar adapter (docs/adapters.md, "calendar").

One record file per entry at
``factories/<factory>/calendars/<calendar folder>/<yyyy-mm>/<id>.md`` in the project's
``nightshift/`` folder (docs/formats.md), with the fields of
schemas/records/calendar-entry.json. The folder comes from ``nslib.calendar.folder`` and
``<yyyy-mm>`` is the month of the entry's ``start``. Ids come from ``nslib.ids``.

``ns.py calendar`` (nslib/calendar.py) checks scope, the one writer and the shared rule before
it calls this adapter; the adapter itself only stores. Nothing is ever deleted: ``cancel`` sets
status ``cancelled``, adds the reason to ``notes`` and keeps the file. An entry stays in the
month folder it was added in, so an update that moves ``start`` into another month is refused
(exit 3): cancel it and add a new entry instead.
"""

from __future__ import annotations

import os
import secrets
from datetime import date, datetime, timezone
from pathlib import Path

from nslib import CheckFailed, NotFound, Refused, UsageError, calendar, ids, records

SCHEMA = "calendar-entry"
FIXED = ("id", "calendar", "skill", "written_at", "role", "run", "updated_by", "updated_at")


def _month(when: str) -> str:
    return when[:7]


def _months(start: str, end: str) -> list[str]:
    """Every yyyy-mm from the month of ``start`` to the month of ``end``, both dates."""
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    if b < a:
        raise UsageError(f"--to {end} is before --from {start}")
    out, y, m = [], a.year, a.month
    while (y, m) <= (b.year, b.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _sort_key(entry: dict):
    s = entry["start"]
    t = datetime.fromisoformat(s.replace("Z", "+00:00")) if "T" in s else datetime.fromisoformat(s + "T00:00:00+00:00")
    return (t.astimezone(timezone.utc), entry["id"])


def _check(fields: dict):
    missing = records.missing_fields(SCHEMA, fields)
    bad = records.bad_values(SCHEMA, fields)
    if missing or bad:
        err = CheckFailed(f"calendar entry misses {missing} or has values not allowed: {bad}")
        err.result = {"missing": missing, "invalid": bad}
        raise err


class Calendar:
    """The calendar operations over entry files. One instance per command."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.root = Path(ctx.root)

    def base(self, factory: str) -> Path:
        return self.root / "factories" / records.check_name(factory, "factory") / "calendars"

    def path(self, factory: str, name: str, start: str, entry_id: str) -> Path:
        return self.base(factory) / calendar.folder(name) / _month(start) / f"{entry_id}.md"

    def _find(self, factory: str, entry_id: str) -> Path:
        records.check_id(entry_id, "entry id")
        hits = sorted(self.base(factory).glob(f"*/*/{entry_id}.md")) if self.base(factory).is_dir() else []
        if not hits:
            raise NotFound(f"no calendar entry {entry_id} in {factory}")
        return hits[0]

    def _out(self, path: Path, fields: dict) -> dict:
        return {**fields, "path": records.rel(self.ctx, path)}

    def get(self, factory: str, entry_id: str) -> dict:
        path = self._find(factory, entry_id)
        return self._out(path, records.read(path)[0])

    def list(self, factory: str, name: str, start: str, end: str) -> list[dict]:
        out = []
        cal = self.base(factory) / calendar.folder(name)
        for month in _months(start, end):
            for p in sorted((cal / month).glob("*.md")) if (cal / month).is_dir() else []:
                fields = records.read(p)[0]
                if fields.get("calendar") == name and start <= str(fields.get("start"))[:10] <= end:
                    out.append(self._out(p, fields))
        return sorted(out, key=_sort_key)

    def add(self, factory: str, fields: dict) -> dict:
        now = records.now_iso(self.ctx)
        for _ in range(ids.NEW_ID_TRIES):
            data = records.stamp({**fields, "updated_by": self.ctx.role, "updated_at": now}, self.ctx,
                                 ids.new_id(self.ctx.role, now=self.ctx.now))
            _check(data)
            path = self.path(factory, data["calendar"], data["start"], data["id"])
            try:
                ids.write_new(path, records.join_front_matter(data))
                return {"id": data["id"], "path": records.rel(self.ctx, path)}
            except FileExistsError:
                continue
        raise Refused(f"no free id for {self.ctx.role}")

    def _rewrite(self, path: Path, fields: dict) -> dict:
        fields = {**fields, "updated_by": self.ctx.role, "updated_at": records.now_iso(self.ctx)}
        _check(fields)
        tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        tmp.write_text(records.join_front_matter(fields), encoding="utf-8")
        os.replace(tmp, path)  # the same file, replaced whole: never removed
        return self._out(path, fields)

    def update(self, factory: str, entry_id: str, changes: dict) -> dict:
        path = self._find(factory, entry_id)
        fields = records.read(path)[0]
        fixed = sorted(k for k in changes if k in FIXED)
        if fixed:
            raise UsageError(f"calendar update can't change {', '.join(fixed)}")
        if "start" in changes and _month(changes["start"]) != _month(fields["start"]):
            raise Refused(f"moving {entry_id} from {_month(fields['start'])} to {_month(changes['start'])} would "
                          "move its file: cancel it and add a new entry")
        return self._rewrite(path, {**fields, **changes})

    def cancel(self, factory: str, entry_id: str, reason: str) -> dict:
        if not str(reason or "").strip():
            raise UsageError("--reason is empty")
        path = self._find(factory, entry_id)
        fields = records.read(path)[0]
        if fields.get("status") == "cancelled":
            return self._out(path, fields)  # cancelling twice changes nothing
        note = f"cancelled: {reason.strip()}"
        notes = f"{fields['notes']}; {note}" if fields.get("notes") else note
        return self._rewrite(path, {**fields, "status": "cancelled", "notes": notes})


def cli(argv, ctx) -> dict:
    """Called only through ``ns.py calendar`` (nslib/calendar.py), which checks first."""
    raise UsageError("use ns.py calendar; this adapter is called through it")
