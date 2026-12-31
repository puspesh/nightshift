"""``tasks from-plan`` with this store: the shared table rules, over one batch.

The table, its checks and what each row becomes are the task files adapter's from_plan.py (docs/plan-tasks.md),
which works on any store that gives it ``list``, ``get``, ``create`` and ``close``. ``PlanStore`` gives it those
four over an open batch, so every task is journaled on its own and the whole plan is saved and waited on once.
The names the core's table check reads (nslib.plans) are passed on from the same file.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from nslib import NotFound

FILES = Path(__file__).resolve().parent.parent / "files"


def shared(stem: str):
    """A module of the task files adapter, which every skill ships beside this one."""
    name = f"ns_task_store_shared_{stem}"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, FILES / f"{stem}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


_rules = shared("from_plan")
KINDS, read_table, check_table, check_limits = _rules.KINDS, _rules.read_table, _rules.check_table, _rules.check_limits


def link_text(link: dict, factory: str) -> str:
    """A task file's link as this store keeps it: ``<factory>:<task>``, or the bare id in its own factory."""
    other = link.get("factory") or factory
    return link["task"] if other == factory else f"{other}:{link['task']}"


def own_fields(fields: dict, factory: str) -> dict:
    """Task file fields as this store's: waits-on links go into ``waits_on``, which holds them here."""
    out = dict(fields)
    links = [x for x in out.pop("links", None) or [] if isinstance(x, dict)]
    waits = list(out.get("waits_on") or [])
    waits += [t for t in (link_text(x, factory) for x in links if x.get("relation") == "waits-on") if t not in waits]
    rest = [x for x in links if x.get("relation") != "waits-on"]
    if rest:
        out["links"] = rest
    out["waits_on"] = waits
    return out


class PlanStore:
    """The four calls from_plan.py makes, on an open batch. Reads are the local database's, where the batch's own
    writes are, and each close names the version it read as its base."""

    def __init__(self, store):
        self.store = store

    def list(self, factory) -> list[dict]:
        return [{"id": tid, "stage": t["stage"]} for tid, t in sorted(self.store.db_tasks().items())]

    def get(self, task_id, factory) -> dict:
        task = self.store.db_tasks().get(task_id)
        if task is None:
            raise NotFound(f"no task {task_id} in {factory}")
        return {"task": task}

    def create(self, factory, fields, lead_number) -> dict:
        fields = own_fields(fields, factory)
        if fields.get("carried_from"):  # the continuation of an earlier version's task keeps its history
            fields["history"] = self.get(fields["carried_from"], factory)["task"].get("history") or []
        return self.store.create(fields, lead_number, prior=True)

    def close(self, task_id, factory, lead_number, reason) -> dict:
        return self.store.close(task_id, lead_number, self.get(task_id, factory)["task"]["version"], reason)


def run(store, plan: str, slug: str, version: int, lead_number) -> dict:
    core = shared("adapter")
    area = store.writer(lead_number).get("area")
    scope, provides = core.plan_limits(store.root, store.factory, area)
    with store.batch(lead_number) as saved:
        out = _rules.from_plan(PlanStore(store), store.factory, plan, slug, version, lead_number,
                               extra_kinds=core.type_task_kinds(store.root, store.factory), scope=scope,
                               provides=provides)
    return {**out, **saved}
