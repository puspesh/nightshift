"""Who touches a factory's store besides its lead (docs/adapters.md, "Other writers" and "Confirming a write").

- The orchestrator confirms new generations on every call that touches the store (``confirm_first``).
- At a factory's end it closes the tasks the change marks ``close`` (``close_for_end``).
- Before a factory's lead starts on this store it copies the factory's task files in (``migrate``).

Both kinds of write go through the store's own steps, in one batch, under a raised lead number and a new epoch.
"""

from __future__ import annotations

from pathlib import Path

from nslib import CheckFailed, NotFound, NsError, Refused, UsageError
from nslib import records

# What the store stamps itself, so a copied task file doesn't bring it.
STAMPS = {"skill", "written_at", "role", "run", "updated_by", "lead_number"}


# --------------------------------------------------------------------------
# The orchestrator's reads
# --------------------------------------------------------------------------

def confirm_first(store) -> dict:
    """The orchestrator's calls confirm the generations nobody has yet; for anyone else, nothing. Returns
    ``{"confirm": {confirmed, bad}}`` when it wrote a confirm file, else {}."""
    if store.ctx.role != "orchestrator" or store.confirm_mode != "second_session":
        return {}
    got = store.confirm()
    did = {k: got[k] for k in ("confirmed", "bad") if got[k]}
    return {"confirm": did} if did else {}


def with_links(got: dict) -> dict:
    """``get`` with the task's ``links`` in the shape every store gives: this one keeps a link to another
    factory's task in ``waits_on`` as ``<factory>:<task>``, and an ending factory's tasks are handed over by
    their links."""
    task = dict(got["task"])
    links = list(task.get("links") or [])
    for w in task.get("waits_on") or []:
        factory, sep, target = str(w).rpartition(":")
        if records.TASK_ID_RE.match(target) and (not sep or records.FACTORY_RE.match(factory)):
            links.append({"factory": factory or task.get("factory"), "task": target, "relation": "waits-on"})
    task["links"] = links
    return {**got, "task": task}


# --------------------------------------------------------------------------
# A factory's end
# --------------------------------------------------------------------------

def _closed_by(root: Path, factory: str, change_id: str) -> list[str]:
    """The task ids an applied end or remove change marks ``close`` for this factory."""
    from nslib import effective, ledger
    change, _, _, _ = effective.read_change(root, records.check_id(change_id, "end change"))
    ends = [change["end"]] if change.get("end") else list((change.get("remove") or {}).get("ends") or [])
    ids = [t["task"] for e in ends if e.get("factory") == factory for t in e.get("tasks") or [] if t.get("to") == "close"]
    if not any(e.get("change") == change_id for e in ledger.events(root, kind="change")):
        raise Refused(f"change {change_id} isn't being applied: no ledger change event")
    return ids


def _raised_number(store) -> int:
    """A lead number only the orchestrator holds: the current one when the store takes the orchestrator's writes
    under it, else one more (``agents raise-lead``)."""
    from nslib import status
    lead = store._lead_entry()
    number = int(lead.get("lead_number") or 0)
    st = store.state()
    mine = st if st and st.get("lead") == number and not (store.local / "writing").exists() else None
    try:
        store._orchestrator_check(mine, number)
        return number
    except Refused:
        return int(status.agents_raise_lead(store.ctx, lead["role"], number)["lead_number"])


def close_for_end(store, task_id: str, change_id: str, reason=None) -> dict:
    """The orchestrator closes a task an end or remove change marks ``close``; safe to repeat.

    The first call closes every task the change marks, in one batch, so an end waits once and not once per
    task; the calls for the others find them closed and change nothing."""
    if records.role_kind(store.root, records.need_role(store.ctx)) != "orchestrator":
        raise Refused("only the orchestrator closes a task for an end change")
    marked = _closed_by(store.root, store.factory, change_id)
    if task_id not in marked:
        raise Refused(f"change {change_id} doesn't close task {task_id} of {store.factory}")
    task = store.get(task_id)["task"]
    if task["stage"] == "done":
        return {"id": task_id, "stage": "done", "closed_reason": task.get("closed_reason"), "changed": False}
    reason = reason or f"factory {store.factory} ended (change {change_id})"
    number, closed = _raised_number(store), []
    with store.batch(number) as saved:
        for tid, t in sorted(store.db_tasks().items()):
            if tid in marked and t["stage"] != "done":
                store.close(tid, number, t["version"], reason)
                closed.append(tid)
    return {"id": task_id, "stage": "done", "closed_reason": reason, "changed": True, "closed": closed,
            "lead_number": number, **saved}


# --------------------------------------------------------------------------
# tasks migrate
# --------------------------------------------------------------------------

def _source(store, own_fields) -> dict:
    """{task id: this store's create fields} from the factory's task files, or CheckFailed listing every file
    that can't be copied."""
    folder = store.root / "factories" / store.factory / "tasks"
    out, problems = {}, []
    for p in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        try:
            fields, body = records.read(p)
            fields = {k: v for k, v in fields.items() if k not in STAMPS and v is not None}
            task_id = fields.pop("id", None)
            if fields.get("factory") not in (None, store.factory):
                raise UsageError(f"it is a task of {fields['factory']}")
            fields = {**own_fields(fields, store.factory), "factory": store.factory, "copied_from": "task file"}
            if fields.get("stage") == "done":
                fields.setdefault("closed_reason", "done")
            if body and body.strip():
                fields["body"] = body
            store.check_create(task_id, fields)
            out[task_id] = fields
        except NsError as exc:
            problems.append({"file": p.name, "problem": str(exc)})
    if problems:
        err = CheckFailed(f"{len(problems)} task file(s) can't be copied; nothing written")
        err.result = {"findings": problems}
        raise err
    if not out:
        raise NotFound(f"{store.factory} has no task files to copy")
    return out


def _in_link_order(tasks: dict) -> list[str]:
    """The ids with a task's own-factory waits before it, so each link finds its target already there."""
    order, seen = [], set()

    def visit(tid):
        if tid in seen or tid not in tasks:
            return
        seen.add(tid)
        for w in tasks[tid].get("waits_on") or []:
            visit(w)
        order.append(tid)

    for tid in sorted(tasks):
        visit(tid)
    return order


def _same(stored: dict, fields: dict) -> bool:
    """Whether a stored task is still this file's copy: made from it and not changed since."""
    history = list(fields.get("history") or [])
    return (stored.get("copied_from") == fields["copied_from"] and len(stored["history"]) == len(history) + 1
            and all(stored.get(k) == v for k, v in fields.items() if k != "history"))


def migrate(store, own_fields, lead_number, dry_run: bool) -> dict:
    """Copy a factory's task files into its store, in one batch. The task files stay as they are, and nothing
    switches ``services.task_store``: that is a change the owner approves.

    ``own_fields`` turns a task file's fields into this store's (from_plan.py). Safe to repeat: tasks an earlier run copied are left alone, and one that differs from its file stops it."""
    tasks = _source(store, own_fields)
    there = store.view()["tasks"]
    copied = [t for t in tasks if t in there and _same(there[t], tasks[t])]
    other = sorted(set(there) - set(copied))
    if other:
        raise Refused(f"{store.factory}'s store already has tasks that aren't copies of its task files as they are "
                      f"now ({', '.join(other[:5])}{', ...' if len(other) > 5 else ''}); nothing written")
    todo = [t for t in _in_link_order(tasks) if t not in copied]
    stages: dict = {}
    for f in tasks.values():
        stages[f.get("stage", "ready")] = stages.get(f.get("stage", "ready"), 0) + 1
    out = {"dry_run": dry_run, "tasks": len(tasks), "stages": stages, "already_copied": len(copied)}
    if dry_run:
        return {**out, "to_copy": todo}
    if records.need_role(store.ctx) != "orchestrator":
        raise Refused("only the orchestrator copies task files into a store, before the factory's lead starts on it")
    if not todo:
        return {**out, "copied": []}
    empty = not store.fs.list("gen") and not store.fs.list("journal")
    started = store.start(lead_number, new_store=empty)
    with store.batch(lead_number) as saved:
        now = store.db_tasks()
        for tid in todo:
            if tid in now:  # an earlier run stopped before its save, and this start replayed it
                if not _same(now[tid], tasks[tid]):
                    raise Refused(f"{tid} in the store differs from its task file; nothing saved")
                continue
            store.create(tasks[tid], lead_number, task_id=tid, prior=True)
    if not saved:  # the start replayed them all, and its own save holds them
        saved = {"generation": started["generation"], "conflicts": started["conflicts"],
                 **store._confirm_wait(started["generation"])}
    return {**out, "copied": todo, **saved}
