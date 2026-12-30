"""``factory end-check NAME``: is a temporary factory's ``ends_when`` met?

Reads the factory's effective ``lifetime`` and ``ends_when`` (the code
``config effective`` uses) and checks the one form it holds:

- ``date``: met on or after that date, in the project's time zone;
- ``goal_met``: the goal's latest reading in the lead's status meets the
  goal's ``target`` in the effective definition, read as a comparison
  (``>= 99.9%``, ``< 1 day``), so a goal where lower is better works too; a
  target that can't be read that way is not met;
- ``tasks_done``: the lead's status has task rows and none is open (every row
  ``done``); no rows at all is not met.

Anyone may run it; it writes nothing. The result carries the block an end
change records as ``condition_met``. A factory that isn't temporary gives
``temporary: false`` and ``met: false``; no lead status file means not met,
since nothing can show the condition.
"""

from __future__ import annotations

import json
import operator
import re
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


# The comparison a goal's target string starts with, then its number; any unit after it is
# words for the reader (the lead reports the value in the target's unit).
TARGET_RE = re.compile(r"^\s*(>=|<=|==|=|>|<|\u2265|\u2264)\s*(-?[0-9][0-9,]*(?:\.[0-9]+)?)(?![0-9.,])")
COMPARE = {">=": operator.ge, "\u2265": operator.ge, "<=": operator.le, "\u2264": operator.le,
           ">": operator.gt, "<": operator.lt, "=": operator.eq, "==": operator.eq}


def read_target(text):
    """(comparison, number) from a goal's target string such as ``>= 99.9%``, or None if it has neither."""
    m = TARGET_RE.match(str(text or ""))
    return (m.group(1), float(m.group(2).replace(",", ""))) if m else None


def _by_goal(statuses, rules, goal):
    defined = next((g for g in rules.get("goals") or [] if isinstance(g, dict) and g.get("id") == goal), None)
    if defined is None:
        return False, f"{goal} isn't one of the factory's goals, so nothing says what meets it"
    target = defined.get("target")
    parsed = read_target(target)
    if parsed is None:
        return False, (f"{goal}'s target {target!r} can't be read as a comparison and a number "
                       f"(such as '>= 99.9%' or '< 1 day'), so it is not met")
    readings = [g for st in statuses for g in st.get("goals") or [] if _goal_id(g.get("goal")) == goal]
    if not readings:
        return False, f"no reading of {goal} in the lead's status"
    latest = max(readings, key=lambda g: records.parse_time(g["measured_at"]))
    value = latest.get("value")
    sign, number = parsed
    met = isinstance(value, (int, float)) and not isinstance(value, bool) and COMPARE[sign](value, number)
    return met, f"{goal} reads {value} against its target {target}, measured {latest['measured_at']}"


def _by_tasks(statuses):
    rows = [t for st in statuses for t in st.get("tasks") or []]
    if not rows:
        return False, "no task rows in the lead's status, so nothing shows the tasks are done"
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
        met, evidence = _by_goal(statuses, rules, ends["goal_met"])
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
