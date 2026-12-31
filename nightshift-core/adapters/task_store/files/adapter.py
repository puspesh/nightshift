"""Task files: the core's task store adapter (docs/adapters.md, "task_store").

One markdown file per task at ``factories/<factory>/tasks/<id>.md`` in the
project's ``nightshift/`` folder, with ``/`` in the task id written as
``__`` (docs/formats.md). Fields are those of schemas/records/task.json;
this adapter adds a few the schema allows as extras:

- ``labels``: extra labels. The factory's own label is the ``factory``
  field and never changes, because it decides who may write the task.
- ``area``: the creating lead's area, when the factory has several.
- ``kind``, ``size``, ``touches``, ``checks``, ``plan``, ``plan_version``:
  copied from the work-plan row (docs/plan-tasks.md).
- ``blocked_on``: what ``--blocked`` added to ``waits_on``, so
  ``--unblock`` takes back only those entries.
- ``decision``: for a split, the decision that allowed it.
- ``carried_from``: the earlier plan version's task this one continues.
- ``history``: every change, as ``{at, actor, lead_number, change}``.
  This is why the manifest says ``records_actor: true``.

Single writer: every write needs ``--lead-number N`` and is refused
(exit 3) unless the caller is the lead of the task's factory (and area)
in status/agents.json, holding lead number N. Project files keep no
history and the last write wins, so this rule is what keeps one writer
per file. When a factory has several leads (one per area), each lead
needs an ``area`` in agents.json and writes only tasks of that area.
Done tasks are never changed. One exception to the single writer: when
an approved end or remove closes a factory, its lead is ending, so the
orchestrator closes each task the change's end block marks ``close``
(``tasks close --end-change ID``), and nothing else.

Stage ``done`` means the task is closed, not that its work was finished:
``closed_reason`` says which. Only ``closed_reason: done`` is finished
work; ``carried to v<N>`` and ``superseded by v<N>`` (from from-plan) and
any other reason are not, and anything that counts finished tasks
(status, goals, the steward) reads ``closed_reason``, never the stage
alone. ``tasks list`` returns it for that reason.

``tasks from-plan`` is built on top of the operations in ``from_plan.py``.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import secrets
from pathlib import Path

from nslib import CheckFailed, NotFound, Refused, UsageError
from nslib import records

HERE = Path(__file__).resolve().parent


def _load_from_plan():
    """from_plan.py beside this file, under a name no other adapter's module can take."""
    spec = importlib.util.spec_from_file_location("ns_task_store_from_plan", HERE / "from_plan.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

STAGES = ("ready", "build", "review", "waiting", "done")
TASK_ID = records.TASK_ID_RE  # one pattern, from schemas/records/common.json
NAME = records.FACTORY_RE
# Fields --set may not change: identity, the writer bookkeeping, and what has
# its own option. done_when, touches and checks are frozen with the plan
# version (P7); changing them is a new plan version.
PROTECTED = {
    "id", "factory", "plan_task", "area", "skill", "written_at", "role", "run",
    "stage", "stage_since", "blocked", "blocked_on", "history", "updated_by",
    "lead_number", "closed_reason", "labels", "links", "done_when", "touches",
    "checks", "plan", "plan_version", "carried_from", "decision",
}


def file_name(task_id: str) -> str:
    return task_id.replace("/", "__") + ".md"


def check_task_id(task_id: str) -> str:
    if not isinstance(task_id, str) or not TASK_ID.match(task_id):
        raise UsageError(f"not a task id (<slug>/v<N>/T<n>): {task_id!r}")
    return task_id


def parse_task_id(task_id: str) -> tuple[str, int, str]:
    """(slug, version, row id), e.g. ('pricing-toggle', 2, 'T3.1')."""
    slug, v, row = check_task_id(task_id).split("/")
    return slug, int(v[1:]), row


class FileStore:
    """The task store operations over task files. One instance per command."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.root = Path(ctx.root)

    # ---- paths and reading ------------------------------------------------

    def path(self, factory: str, task_id: str) -> Path:
        return self.root / "factories" / factory / "tasks" / file_name(task_id)

    def factories(self) -> list[str]:
        base = self.root / "factories"
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if p.is_dir() and NAME.match(p.name))

    def find(self, task_id: str, factory: str | None = None) -> tuple[str, Path]:
        check_task_id(task_id)
        names = [factory] if factory else self.factories()
        hits = [(f, self.path(f, task_id)) for f in names if self.path(f, task_id).is_file()]
        if not hits:
            where = f"factory {factory}" if factory else "any factory"
            raise NotFound(f"no task {task_id} in {where}")
        if len(hits) > 1:
            raise UsageError(f"task {task_id} is in several factories ({', '.join(f for f, _ in hits)}); give --factory")
        return hits[0]

    def read(self, task_id: str, factory: str | None = None) -> tuple[str, dict, str]:
        factory, path = self.find(task_id, factory)
        fields, body = records.read(path)
        return factory, fields, body

    def exists(self, factory: str, task_id: str) -> bool:
        return self.path(factory, task_id).is_file()

    # ---- the single-writer rule -------------------------------------------

    def writer(self, factory: str | None, lead_number, task: dict | None = None) -> tuple[str, dict]:
        """Check the caller may write this factory's tasks. Returns (factory, agent)."""
        role = records.need_role(self.ctx)
        if lead_number is None:
            raise UsageError("task store writes need --lead-number N")
        agent = records.find_agent(self.root, role)
        if not agent or agent.get("kind") != "lead":
            raise Refused(f"{role} is not a lead in status/agents.json; only the factory's lead writes its tasks")
        factory = factory or agent.get("factory")
        if agent.get("factory") != factory:
            raise Refused(f"{role} leads {agent.get('factory')!r}, not {factory!r}; only that factory's lead writes its tasks")
        held = agent.get("lead_number")
        if held is None or int(held) != int(lead_number):
            raise Refused(f"stale lead number: {role} gave {lead_number}, status/agents.json has {held}")
        leads = [a for a in records.load_agents(self.root) if a.get("kind") == "lead" and a.get("factory") == factory]
        if len(leads) > 1 and not agent.get("area"):
            raise Refused(f"{factory} has {len(leads)} leads; {role} needs an area in status/agents.json")
        if task is not None and (task.get("area") or len(leads) > 1) and task.get("area") != agent.get("area"):
            raise Refused(f"task belongs to area {task.get('area')!r}; {role} leads area {agent.get('area')!r}")
        return factory, agent

    # ---- writing ----------------------------------------------------------

    def _entry(self, lead_number, change: str) -> dict:
        return {"at": records.now_iso(self.ctx), "actor": self.ctx.role,
                "lead_number": int(lead_number), "change": change}

    def _rewrite(self, factory: str, fields: dict, body: str, lead_number, changes: list[str]):
        """Replace a task file in place: stamp the writer, add history, check fields, swap atomically."""
        fields = dict(fields)
        fields["written_at"] = records.now_iso(self.ctx)
        fields["updated_by"] = self.ctx.role
        fields["lead_number"] = int(lead_number)
        fields["history"] = list(fields.get("history") or []) + [self._entry(lead_number, c) for c in changes]
        missing = records.missing_fields("task", fields)
        if missing:
            err = CheckFailed(f"task misses required fields: {', '.join(missing)}")
            err.result = {"missing": missing}
            raise err
        path = self.path(factory, fields["id"])
        tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        tmp.write_text(records.join_front_matter(fields, body), encoding="utf-8")
        os.replace(tmp, path)
        return fields

    def create(self, factory: str | None, fields: dict, lead_number, body: str = "") -> dict:
        factory, agent = self.writer(factory, lead_number)
        fields = dict(fields)
        task_id = check_task_id(fields.get("id"))
        slug, version, row = parse_task_id(task_id)
        bad = [k for k in ("history", "updated_by", "lead_number") if k in fields]
        if bad:
            raise UsageError(f"create sets these itself: {', '.join(bad)}")
        if "closed_reason" in fields and fields.get("stage") != "done":
            raise UsageError("closed_reason goes only on a task created done (a carried done task)")
        if "." in row:  # a split: its parent exists, and the decision that allowed it is cited
            parent = f"{slug}/v{version}/{row.rsplit('.', 1)[0]}"
            if not self.exists(factory, parent):
                raise NotFound(f"split {task_id} has no parent task {parent} in {factory}")
            if not fields.get("decision"):
                raise UsageError(f"split {task_id} needs decision=<id> from decisions.md")
            fields.setdefault("plan_task", parent)
        stage = fields.setdefault("stage", "ready")
        if stage not in STAGES:
            raise UsageError(f"stage must be one of {', '.join(STAGES)}")
        history = []
        carried = fields.get("carried_from")
        if carried:
            # The continuation of an earlier version's task keeps its history.
            _, old, _ = self.read(carried, factory)
            history = list(old.get("history") or [])
        fields.setdefault("plan_task", task_id)
        fields.setdefault("stage_since", records.now_iso(self.ctx))
        fields.setdefault("blocked", False)
        fields.setdefault("depends", [])
        fields.setdefault("waits_on", [])
        fields.setdefault("owner", self.ctx.role)
        fields.setdefault("links", [])
        fields.setdefault("labels", [])
        if agent.get("area"):
            fields.setdefault("area", agent["area"])
        fields["updated_by"] = self.ctx.role
        fields["lead_number"] = int(lead_number)
        change = f"created from {carried}" if carried else "created"
        fields["history"] = history + [self._entry(lead_number, change)]
        try:
            out = records.write_record(self.ctx, "task", fields, body, factory=factory,
                                       lead_number=lead_number)
        except Refused as exc:
            if self.exists(factory, task_id):
                raise Refused(f"task {task_id} already exists in {factory}") from None
            raise exc
        return {"id": out["id"], "path": out["path"], "hash": out["hash"]}

    def _open_for_write(self, task_id, factory, lead_number):
        factory, fields, body = self.read(task_id, factory)
        self.writer(factory, lead_number, fields)
        if fields.get("stage") == "done":
            raise Refused(f"task {task_id} is done; done tasks are never changed")
        return factory, fields, body

    def update(self, task_id, factory, lead_number, stage=None, blocked=None, unblock=False, sets=None) -> dict:
        factory, fields, body = self._open_for_write(task_id, factory, lead_number)
        changes = []
        if stage is not None:
            if stage == "done":
                raise UsageError("use tasks close to finish a task")
            if stage not in STAGES:
                raise UsageError(f"stage must be one of {', '.join(STAGES)}")
            if stage != fields.get("stage"):
                changes.append(f"stage {fields.get('stage')} -> {stage}")
                fields["stage"] = stage
                fields["stage_since"] = records.now_iso(self.ctx)
        if blocked is not None and unblock:
            raise UsageError("give --blocked or --unblock, not both")
        if blocked is not None:
            fields["blocked"] = True
            on = list(fields.get("blocked_on") or [])
            waits = list(fields.get("waits_on") or [])
            if blocked not in waits:
                waits.append(blocked)
                on.append(blocked)
            fields["waits_on"], fields["blocked_on"] = waits, on
            changes.append(f"blocked on {blocked}")
        if unblock:
            on = set(fields.get("blocked_on") or [])
            fields["waits_on"] = [w for w in fields.get("waits_on") or [] if w not in on]
            fields["blocked"] = False
            fields.pop("blocked_on", None)
            changes.append("unblocked")
        for key, value in (sets or {}).items():
            if key in PROTECTED:
                raise UsageError(f"--set can't change {key}; use its own option, or a new plan version for frozen fields")
            if fields.get(key) != value:
                fields[key] = value
                changes.append(f"set {key}")
        if not changes:
            return {"id": task_id, "stage": fields.get("stage"), "changed": False}
        fields = self._rewrite(factory, fields, body, lead_number, changes)
        return {"id": task_id, "stage": fields["stage"], "changed": True}

    def close(self, task_id, factory, lead_number, reason=None) -> dict:
        factory, fields, body = self._open_for_write(task_id, factory, lead_number)
        reason = reason or "done"
        fields["stage"] = "done"
        fields["stage_since"] = records.now_iso(self.ctx)
        fields["closed_reason"] = reason
        self._rewrite(factory, fields, body, lead_number, [f"closed: {reason}"])
        return {"id": task_id, "stage": "done", "closed_reason": reason}

    def close_for_end(self, task_id, factory, end_change: str, reason=None) -> dict:
        """The orchestrator closes a task an end or remove change marks close; safe to repeat."""
        from nslib import effective as eff
        if records.role_kind(self.root, records.need_role(self.ctx)) != "orchestrator":
            raise Refused("only the orchestrator closes a task for an end change")
        change, _, _, _ = eff.read_change(self.root, records.check_id(end_change, "end change"))
        ends = [change["end"]] if change.get("end") else list((change.get("remove") or {}).get("ends") or [])
        if not any(e.get("factory") == factory and {"task": task_id, "to": "close"} in (e.get("tasks") or [])
                   for e in ends):
            raise Refused(f"change {end_change} doesn't close task {task_id} of {factory}")
        from nslib import ledger
        if not any(e.get("change") == end_change for e in ledger.events(self.root, kind="change")):
            raise Refused(f"change {end_change} isn't being applied: no ledger change event")
        factory, fields, body = self.read(task_id, factory)
        if fields.get("stage") == "done":
            return {"id": task_id, "stage": "done", "closed_reason": fields.get("closed_reason"), "changed": False}
        reason = reason or f"factory {factory} ended (change {end_change})"
        fields["stage"] = "done"
        fields["stage_since"] = records.now_iso(self.ctx)
        fields["closed_reason"] = reason
        self._rewrite(factory, fields, body, fields.get("lead_number") or 0, [f"closed: {reason}"])
        return {"id": task_id, "stage": "done", "closed_reason": reason, "changed": True}

    def label(self, task_id, factory, lead_number, add=None, remove=None) -> dict:
        factory, fields, body = self._open_for_write(task_id, factory, lead_number)
        name = add or remove
        if not name or (add and remove):
            raise UsageError("give --add LABEL or --remove LABEL")
        if not NAME.match(name):
            raise UsageError(f"bad label {name!r}: lowercase letters, digits and hyphens")
        if name == factory or name in self.factories():
            raise Refused(f"{name!r} is a factory's label; it decides who writes the task and never changes")
        labels = list(fields.get("labels") or [])
        if add and name not in labels:
            labels.append(name)
        if remove and name in labels:
            labels.remove(name)
        if labels != list(fields.get("labels") or []):
            fields["labels"] = labels
            self._rewrite(factory, fields, body, lead_number, [f"label {'+' if add else '-'}{name}"])
        return {"labels": [factory] + labels}

    def link(self, task_id, factory, lead_number, waits_on: str) -> dict:
        factory, fields, body = self._open_for_write(task_id, factory, lead_number)
        other_factory, _, other = waits_on.rpartition(":")
        other_factory = other_factory or factory
        if other_factory not in self.factories():
            raise NotFound(f"no factory {other_factory}")
        self.find(other, other_factory)  # it must exist; reading another factory is fine
        if other_factory == factory and other == task_id:
            raise UsageError("a task can't wait on itself")
        links = list(fields.get("links") or [])
        link = {"factory": other_factory, "task": other, "relation": "waits-on"}
        if link not in links:
            links.append(link)
            fields["links"] = links
            self._rewrite(factory, fields, body, lead_number, [f"link waits-on {other_factory}:{other}"])
        return {"links": links}

    # ---- reading ----------------------------------------------------------

    def list(self, factory=None, stage=None, blocked=None) -> list[dict]:
        if stage is not None and stage not in STAGES:
            raise UsageError(f"stage must be one of {', '.join(STAGES)}")
        names = [factory] if factory else self.factories()
        out = []
        for f in names:
            folder = self.root / "factories" / f / "tasks"
            if not folder.is_dir():
                continue
            for p in sorted(folder.glob("*.md")):
                fields, _ = records.read(p)
                if stage is not None and fields.get("stage") != stage:
                    continue
                if blocked is not None and bool(fields.get("blocked")) != blocked:
                    continue
                out.append({k: fields.get(k) for k in
                            ("id", "factory", "title", "stage", "blocked", "owner", "closed_reason")})
        return out

    def get(self, task_id, factory=None) -> dict:
        factory, fields, body = self.read(task_id, factory)
        history = list(fields.pop("history", None) or [])
        return {"task": fields, "history": history, "body": body}


def type_task_kinds(root, factory: str) -> list[str]:
    """The task kinds the factory's type adds (``task_kinds`` in type.yaml), from its effective rules."""
    from nslib import effective
    try:
        rules, _ = effective.effective(root, factory)
    except NotFound:
        return []  # no factory config yet: the base kinds only
    return list(rules.get("task_kinds") or [])


def plan_limits(root, factory: str, area: str | None):
    """(scope, provides) for tasks from-plan: the lead's area scope (else the factory's),
    and a lookup of another factory's provides (None when there is no such factory).
    (None, None) when the factory has no config yet."""
    from nslib import effective
    try:
        rules, _ = effective.effective(root, factory)
    except NotFound:
        return None, None
    areas = [x for x in rules.get("areas") or [] if isinstance(x, dict)]
    mine = next((x for x in areas if x.get("name") == area), None) or (areas[0] if len(areas) == 1 else None)
    scope = (mine or {}).get("scope") or rules.get("scope")

    def provides(other):
        try:
            return list(effective.effective(root, other)[0].get("provides") or [])
        except NotFound:
            return None

    return (scope if isinstance(scope, dict) else None), provides


# --------------------------------------------------------------------------
# CLI: tasks <subcommand> (docs/cli.md, "tasks")
# --------------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(f"{self.prog}: {message}")


def _parse(prog, argv, build):
    p = _Parser(prog=prog, add_help=False)
    build(p)
    args, extra = p.parse_known_args(argv)
    if extra:
        raise UsageError(f"{prog}: unknown arguments: {' '.join(extra)}")
    return args


def _writes(p):
    p.add_argument("--factory")
    p.add_argument("--lead-number", type=int)


def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("tasks needs a subcommand")
    sub, rest = argv[0], argv[1:]
    store = FileStore(ctx)

    if sub == "create":
        def b(p):
            _writes(p)
            p.add_argument("--from", dest="from_path")
            p.add_argument("--set", action="append", default=[])
        a = _parse("tasks create", rest, b)
        if not a.from_path and not a.set:
            raise UsageError("tasks create needs --from FILE or --set")
        fields, body = records.load_input(a.from_path, a.set)
        return store.create(a.factory, fields, a.lead_number, body)

    if sub == "update":
        def b(p):
            _writes(p)
            p.add_argument("id")
            p.add_argument("--stage")
            p.add_argument("--blocked")
            p.add_argument("--unblock", action="store_true")
            p.add_argument("--set", action="append", default=[])
        a = _parse("tasks update", rest, b)
        return store.update(a.id, a.factory, a.lead_number, stage=a.stage, blocked=a.blocked,
                            unblock=a.unblock, sets=records.parse_sets(a.set))

    if sub == "close":
        def b(p):
            _writes(p)
            p.add_argument("id")
            p.add_argument("--reason")
            p.add_argument("--end-change")
        a = _parse("tasks close", rest, b)
        if a.end_change:
            if not a.factory:
                raise UsageError("tasks close --end-change needs --factory")
            return store.close_for_end(a.id, a.factory, a.end_change, a.reason)
        return store.close(a.id, a.factory, a.lead_number, a.reason)

    if sub == "label":
        def b(p):
            _writes(p)
            p.add_argument("id")
            p.add_argument("--add")
            p.add_argument("--remove")
        a = _parse("tasks label", rest, b)
        return store.label(a.id, a.factory, a.lead_number, add=a.add, remove=a.remove)

    if sub == "link":
        def b(p):
            _writes(p)
            p.add_argument("id")
            p.add_argument("--waits-on", required=True)
        a = _parse("tasks link", rest, b)
        return store.link(a.id, a.factory, a.lead_number, a.waits_on)

    if sub == "list":
        def b(p):
            p.add_argument("--factory")
            p.add_argument("--stage")
            p.add_argument("--blocked", action="store_true")
        a = _parse("tasks list", rest, b)
        return {"tasks": store.list(a.factory, a.stage, True if a.blocked else None)}

    if sub == "get":
        def b(p):
            p.add_argument("id")
            p.add_argument("--factory")
        a = _parse("tasks get", rest, b)
        got = store.get(a.id, a.factory)
        return {"task": got["task"], "history": got["history"]}

    if sub == "from-plan":
        def b(p):
            _writes(p)
            p.add_argument("--plan", required=True)
            p.add_argument("--slug", required=True)
            p.add_argument("--version", type=int, required=True)
        a = _parse("tasks from-plan", rest, b)
        factory, agent = store.writer(a.factory, a.lead_number)
        scope, provides = plan_limits(ctx.root, factory, agent.get("area"))
        return _load_from_plan().from_plan(store, factory, a.plan, a.slug, a.version, a.lead_number,
                                           extra_kinds=type_task_kinds(ctx.root, factory),
                                           scope=scope, provides=provides)

    raise UsageError(f"unknown subcommand: tasks {sub}")
