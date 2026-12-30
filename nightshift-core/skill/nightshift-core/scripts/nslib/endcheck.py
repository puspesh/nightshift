"""``factory end-check NAME``: is a temporary factory's ``ends_when`` met?

Reads the factory's effective ``lifetime`` and ``ends_when`` (the code
``config effective`` uses) and checks the one form it holds:

- ``date``: met on or after that date, in the project's time zone;
- ``goal_met``: the goal's latest reading in the lead's status says met
  (its ``value`` has reached its ``target``);
- ``tasks_done``: the lead's status lists no open task (every row ``done``).

Anyone may run it; it writes nothing. The result carries the block an end
change records as ``condition_met``. A factory that isn't temporary gives
``temporary: false`` and ``met: false``; no lead status file means not met,
since nothing can show the condition.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from . import UsageError, records
from . import effective as eff

FORMS = ("date", "goal_met", "tasks_done")


def _today(root, clock) -> date:
    ns = eff.read_yaml_if(Path(root) / "nightshift.yaml") or {}
    try:
        from zoneinfo import ZoneInfo
        return clock.astimezone(ZoneInfo(ns.get("time_zone") or "UTC")).date()
    except Exception:  # noqa: BLE001 - an unknown zone falls back to UTC, as status.py does
        return clock.date()


def _statuses(root, factory) -> list[dict]:
    fdir = Path(root) / "factories" / factory
    out = []
    for p in sorted(fdir.glob("status.json")) + sorted(fdir.glob("status-*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except ValueError as exc:
            raise records.BadRecord(f"factories/{factory}/{p.name}: not valid JSON ({exc})") from None
    return out


def _by_date(root, clock, value):
    today = _today(root, clock)
    try:
        end = date.fromisoformat(str(value))
    except ValueError:
        raise records.BadRecord(f"ends_when date is not a date: {value!r}") from None
    return today >= end, f"ends {end.isoformat()}; today is {today.isoformat()} in the project's time zone"


def _goal_id(text) -> str:
    return str(text or "").split(":")[0].split()[0] if str(text or "").strip() else ""


def _by_goal(statuses, goal):
    readings = [g for st in statuses for g in st.get("goals") or [] if _goal_id(g.get("goal")) == goal]
    if not readings:
        return False, f"no reading of {goal} in the lead's status"
    latest = max(readings, key=lambda g: records.parse_time(g["measured_at"]))
    value, target = latest.get("value"), latest.get("target")
    met = isinstance(value, (int, float)) and isinstance(target, (int, float)) and value >= target
    return met, f"{goal} reads {value} of target {target}, measured {latest['measured_at']}"


def _by_tasks(statuses):
    rows = [t for st in statuses for t in st.get("tasks") or []]
    open_ = [t.get("id") for t in rows if t.get("stage") != "done"]
    return not open_, f"{len(open_)} open task(s) of {len(rows)} in the lead's status"


def check(ctx, factory: str) -> dict:
    records.check_name(factory, "factory", records.FACTORY_RE)
    root, clock = Path(ctx.root), ctx.now
    rules, _ = eff.effective(root, factory)  # exit 4 for an unknown factory
    checked_at = records.now_iso(ctx)
    out = {"factory": factory, "temporary": rules.get("lifetime") == "temporary", "met": False,
           "ends_when": None, "evidence": None, "checked_at": checked_at, "condition_met": None}
    if not out["temporary"]:
        out["evidence"] = "the factory isn't temporary"
        return out
    ends = rules.get("ends_when") or {}
    form = next((f for f in FORMS if f in ends), None)
    if form is None:
        out["evidence"] = "a temporary factory with no ends_when; it ends only by the owner's end change"
        return out
    statuses = _statuses(root, factory)
    if form == "date":
        met, evidence = _by_date(root, clock, ends["date"])
    elif not statuses:
        met, evidence = False, "no status file from the factory's lead, so nothing shows the condition"
    elif form == "goal_met":
        met, evidence = _by_goal(statuses, ends["goal_met"])
    else:
        met, evidence = _by_tasks(statuses)
    out.update(met=met, ends_when=form, evidence=evidence)
    out["condition_met"] = {"met": met, "ends_when": form, "evidence": evidence, "checked_at": checked_at}
    return out


def cli(argv: list[str], ctx) -> dict:
    argv = list(argv)
    if len(argv) != 2 or argv[0] != "end-check":
        raise UsageError("usage: factory end-check NAME")
    return check(ctx, argv[1])
