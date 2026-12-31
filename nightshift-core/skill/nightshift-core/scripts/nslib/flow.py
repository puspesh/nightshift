"""status/flow.json: the work stages, counted from the records each stage's owner writes.

Eight stages, keys as in ``stage_wait_limits`` plus ``live``. Nothing new is
logged: every item is read from the record its owner already writes.

| stage            | in it now                                           | left it                       |
|------------------|-----------------------------------------------------|-------------------------------|
| in               | intake items received in the last 24 hours (rate)   | -                             |
| triage           | event intake items not yet triaged                  | ``triaged_at``                |
| queue            | intake items not taken or rejected in the lead's    | the ``taken`` entry's ``at``; |
|                  | status.json; tasks in ``ready`` or ``waiting``      | run record timelines          |
| plan             | status.json plans in ``draft`` or ``waiting``       | -                             |
| build, review    | status.json tasks in that stage                     | run record timelines          |
| waiting_on_owner | status/waiting.json items (doc edits left out)      | the request's closing event   |
| live             | effects done whose check has no result yet          | a ``verified`` check event    |

Task stages are read from the leads' status.json and run record timelines,
never from a task store, so the numbers are the same with any adapter.
Blocked is a flag: a blocked task counts in its stage and its blocked count.

Times are whole seconds. ``median`` is over the items that left the stage in
the last 7 days; ``finished_24h`` counts those that left in the last 24 hours.
Limits come from the effective ``stage_wait_limits`` (the schema's defaults,
then nightshift.yaml, then the factory's own rules on top). Only the
orchestrator writes the file (status/ has one writer); wiring into ns.py and
``status rebuild`` is separate. In the all-factories view every item is judged
against its own factory's limit, so its state is the worst of any factory and
its ``limit`` is null.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from statistics import median

from . import Refused, UsageError, ledger, records
from . import effective as eff

STAGES = ("in", "triage", "queue", "plan", "build", "review", "waiting_on_owner", "live")
TASK_STAGE = {"ready": "queue", "waiting": "queue", "build": "build", "review": "review"}
OPEN_PLANS = ("draft", "waiting")
CLOSING = ("approval", "answer", "withdrawn", "expired")
CHECK_RESULTS = ("verified", "failed", "unverifiable")
DONE = ("done", "done-by-owner")
UNITS = {"m": 60, "h": 3600, "d": 86400}
DAY, WEEK = timedelta(hours=24), timedelta(days=7)


# --------------------------------------------------------------------------
# Limits


def seconds(duration) -> int | None:
    """'5m' -> 300; None for anything that isn't a duration."""
    text = str(duration or "")
    if len(text) < 2 or text[-1] not in UNITS or not text[:-1].isdigit():
        return None
    return int(text[:-1]) * UNITS[text[-1]]


def _merge_limits(*layers) -> dict:
    out = {}
    for layer in layers:
        for stage, value in (layer or {}).items():
            if seconds(value) is not None:
                out[stage] = seconds(value)
    return out


def default_limits(root) -> dict:
    """The schema's defaults with nightshift.yaml's stage_wait_limits on top, in seconds."""
    node, _ = eff.root_node("nightshift")
    defs = node.get("$defs", {}).get("stage_wait_limits", {}).get("properties", {})
    ns = eff.read_yaml_if(Path(root) / "nightshift.yaml") or {}
    return _merge_limits({k: v.get("default") for k, v in defs.items()}, ns.get("stage_wait_limits"))


def factory_limits(root, factory, defaults) -> dict:
    """The factory's effective stage_wait_limits (the code `config effective` uses) over the defaults."""
    rules, _ = eff.effective(root, factory)
    return {**defaults, **_merge_limits(rules.get("stage_wait_limits"))}


# --------------------------------------------------------------------------
# Reading the records


def _t(value):
    return records.parse_time(value) if value else None


def _md_records(folder: Path):
    if not folder.is_dir():
        return []
    return [records.read(p)[0] for p in sorted(folder.glob("*.md")) if not p.name.startswith(".")]


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise records.BadRecord(f"{path.name}: not valid JSON ({exc})") from None


def factories(root) -> list[str]:
    ns = eff.read_yaml_if(Path(root) / "nightshift.yaml") or {}
    named = [f for f in ns.get("factories") or [] if isinstance(f, str)]
    on_disk = sorted(p.name for p in (Path(root) / "factories").glob("*") if p.is_dir())
    return named + [f for f in on_disk if f not in named]


def _statuses(root, factory) -> list[dict]:
    fdir = Path(root) / "factories" / factory
    paths = sorted(fdir.glob("status.json")) + sorted(fdir.glob("status-*.json"))
    return [_json(p) for p in paths]


def _runs(root, factory) -> list[dict]:
    base = Path(root) / "factories" / factory / "runs"
    out = []
    if base.is_dir():
        for month in sorted(p for p in base.iterdir() if p.is_dir()):
            out += _md_records(month)
    return out


# --------------------------------------------------------------------------
# Items: (factory, since, blocked) now in a stage; (factory, left_at, spent) for each that left


class Collect:
    def __init__(self):
        self.now = {s: [] for s in STAGES}
        self.left = {s: [] for s in STAGES}
        self.failed = []  # factories with an effect whose latest check failed or was unverifiable in 24 hours

    def item(self, stage, factory, since, blocked=False):
        self.now[stage].append((factory, since, bool(blocked)))

    def leave(self, stage, factory, started, left_at):
        if started and left_at and left_at >= started:
            self.left[stage].append((factory, left_at, int((left_at - started).total_seconds())))


def _intake_and_tasks(c, root, factory, clock):
    statuses = _statuses(root, factory)
    taken = {}
    for st in statuses:
        for entry in st.get("taken") or []:
            if entry.get("intake"):
                taken[entry["intake"]] = _t(entry.get("at"))
    for item in _md_records(Path(root) / "factories" / factory / "intake"):
        received, triaged = _t(item.get("received_at")), _t(item.get("triaged_at"))
        if received and clock - received <= DAY:
            c.item("in", factory, received)
        if item.get("kind") == "event":
            c.leave("triage", factory, received, triaged)
            if received and not triaged:
                c.item("triage", factory, received)
                continue
        queued_at = triaged or received
        iid = item.get("id")
        if iid in taken:
            c.leave("queue", factory, queued_at, taken[iid])
        elif queued_at:
            c.item("queue", factory, queued_at)
    for st in statuses:
        for task in st.get("tasks") or []:
            stage = TASK_STAGE.get(task.get("stage"))
            if stage:
                c.item(stage, factory, _t(task.get("stage_since")), task.get("blocked"))
        for plan in st.get("plans") or []:
            if plan.get("status") in OPEN_PLANS:
                c.item("plan", factory, _plan_since(root, factory, plan))
    _timelines(c, root, factory)


def _plan_since(root, factory, plan):
    """When the plan's wait started: the row's ``since`` (when its PR or card was opened) if the lead gave it,
    else the earliest run for the plan's version (``plan: slug/vN``); None when neither is there."""
    try:
        since = _t(plan.get("since"))
    except UsageError:  # not a time: the schema refuses it, so fall back as if it weren't there
        since = None
    if since:
        return since
    name = f"{plan.get('slug')}/v{plan.get('version')}"
    starts = [_t((r.get("trigger") or {}).get("at")) for r in _runs(root, factory) if r.get("plan") == name]
    starts = [s for s in starts if s]
    return min(starts) if starts else None


def _timelines(c, root, factory):
    """Stage spells per task from every run record's timeline; a spell ends at the task's next stage."""
    changes = {}
    for run in _runs(root, factory):
        for entry in run.get("timeline") or []:
            if entry.get("task") and entry.get("stage") and entry.get("at"):
                changes.setdefault(entry["task"], []).append((_t(entry["at"]), entry["stage"]))
    for steps in changes.values():
        steps.sort()
        current, since = None, None
        for at, stage in steps:
            flow_stage = TASK_STAGE.get(stage)
            if flow_stage == current:
                continue  # ready -> waiting stays in queue
            if current:
                c.leave(current, factory, since, at)
            current, since = flow_stage, at


def _waiting(c, root):
    data = records.read_json(Path(root) / "status" / "waiting.json", {}) or {}
    since = {}
    for item in data.get("items") or []:
        if str(item.get("number", "")).startswith("L-"):
            continue  # doc edits lapse by themselves
        c.item("waiting_on_owner", item.get("factory"), _t(item.get("since")))
    for e in ledger.events(root, kind="asked"):
        if str(e.get("number", "")).startswith("R-"):
            since.setdefault(e.get("request"), _t(e.get("written_at")))
    for e in ledger.events(root, kind=CLOSING):
        rid = e.get("request")
        if rid in since:
            c.leave("waiting_on_owner", e.get("factory"), since.pop(rid), _t(e.get("written_at")))


def _live(c, root, clock):
    done, last = {}, {}
    for e in ledger.events(root, kind=DONE):
        done.setdefault(e.get("effect_id"), e)
    for e in ledger.events(root, kind=CHECK_RESULTS + ("pending-check",)):
        last[e.get("effect_id")] = e
    for eid, d in done.items():
        at, check = _t(d.get("written_at")), last.get(eid)
        kind = (check or {}).get("kind")
        if kind in (None, "pending-check"):
            c.item("live", d.get("factory"), at)
        elif kind == "verified":
            c.leave("live", d.get("factory"), at, _t(check.get("written_at")))
        elif kind in ("failed", "unverifiable") and clock - _t(check.get("written_at")) <= DAY:
            c.failed.append(d.get("factory"))  # a check that failed or can't be done needs a look


# --------------------------------------------------------------------------
# Stage numbers, state and bottleneck
#
# Every item is judged against its own factory's limit (a project-level item
# against the defaults), so the all-factories view shows the worst state of
# any factory and the bottleneck with the largest ratio over its limit. Its
# `limit` is null, since the factories' limits can differ.


def _state(stage, items, limit_of, clock, failed):
    """(state, the largest wait/limit ratio of any item, or None)."""
    if stage == "live":
        return ("red" if failed or any(b for _, _, b in items) else "green"), None
    ratios = [(clock - since).total_seconds() / limit_of(f)
              for f, since, _ in items if since and limit_of(f) and stage != "in"]
    worst = max(ratios) if ratios else None
    if any(b for _, _, b in items) or (worst is not None and worst > 1):
        return "red", worst
    if worst is not None and worst >= 0.6:
        return "amber", worst
    return "green", worst


def _stage(stage, items, left, limit, limit_of, clock, failed):
    waits = [int((clock - since).total_seconds()) for _, since, _ in items if since and stage != "in"]
    blocked = [int((clock - since).total_seconds()) for _, since, b in items if b and since]
    week = [spent for _, at, spent in left if clock - at <= WEEK]
    state, worst = _state(stage, items, limit_of, clock, failed)
    return {
        "count": len(items),
        "oldest_wait": max(waits) if waits else None,
        "blocked": sum(1 for _, _, b in items if b),
        "oldest_blocked_wait": max(blocked) if blocked else None,
        "limit": None if stage == "live" else limit,
        "median": int(median(week)) if week else None,
        "finished_24h": (len(items) if stage == "in" else sum(1 for _, at, _ in left if clock - at <= DAY)),
        "state": state,
    }, worst


def bottleneck(stages: dict, ratios: dict) -> str | None:
    """A blocked stage first (the oldest blocked wait wins), else the stage furthest over its limit."""
    blocked = [(s["oldest_blocked_wait"] or 0, k) for k, s in stages.items() if k != "live" and s["blocked"]]
    if blocked:
        return max(blocked)[1]
    over = [(r, k) for k, r in ratios.items() if k != "live" and r is not None and r > 1]
    return max(over)[1] if over else None


def _view(c, clock, limit_of, factory=None):
    keep = (lambda f: True) if factory is None else (lambda f: f == factory)
    stages, ratios = {}, {}
    for s in STAGES:
        limit = limit_of(factory).get(s) if factory is not None else None
        stages[s], ratios[s] = _stage(
            s, [i for i in c.now[s] if keep(i[0])], [x for x in c.left[s] if keep(x[0])], limit,
            lambda f, s=s: limit_of(f).get(s), clock, any(keep(f) for f in c.failed))
    return {"stages": stages, "bottleneck": bottleneck(stages, ratios)}


def build(ctx) -> dict:
    """flow.json's content (without skill and written_at)."""
    root, clock = Path(ctx.root), ctx.now
    c = Collect()
    names = factories(root)
    for f in names:
        _intake_and_tasks(c, root, f, clock)
    _waiting(c, root)
    _live(c, root, clock)
    defaults = default_limits(root)
    limits = {f: factory_limits(root, f, defaults) for f in names}

    def limit_of(f):
        return limits.get(f, defaults)

    out = _view(c, clock, limit_of)
    out["factories"] = {f: _view(c, clock, limit_of, f) for f in names}
    return out


def write(ctx) -> dict:
    """Orchestrator only: write status/flow.json when its content changed; return it with written or unchanged."""
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "orchestrator":
        raise Refused("only the orchestrator writes status/flow.json")
    data = build(ctx)
    path = Path(ctx.root) / "status" / "flow.json"
    changed = records.write_json_if_changed(path, data, ctx)
    return {**data, ("written" if changed else "unchanged"): [records.rel(ctx, path)]}
