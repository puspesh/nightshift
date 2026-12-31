#!/usr/bin/env python3
"""ns.py: the nightshift core skill's one script.

A table dispatcher. Each command (or "command subcommand") maps to a module in
nslib that exposes ``cli(argv, ctx) -> dict``; argv starts with the
subcommand and ctx carries root, role, run, now and command. ns.py adds
``ok`` and ``command`` and prints exactly one JSON object. Errors from
nslib become the exit codes in docs/cli.md; an error's ``result`` dict
(findings and the like) is merged into the output. A module that isn't
built yet exits 9, so later tasks add behaviour without editing this file.

Usage: ns.py [--root PATH] [--role ROLE] [--run ID] [--now ISO] <command> ...
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from nslib import NotEnabled, NotFound, NsError, UsageError  # noqa: E402

# command, or "command subcommand" -> "module:function" (function defaults to cli)
TABLE = {
    "id": "builtin:id_cli",
    "hash": "nslib.hashing",
    "record": "nslib.records",
    "ledger": "nslib.ledger",
    "number": "nslib.numbers",
    "lesson": "nslib.lessons",
    "lessons": "nslib.lessons:lessons_cli",
    "status": "nslib.status",
    "status publish": "nslib.page",
    "agents": "nslib.status:agents_cli",
    "effect": "nslib.effects",
    "config effective": "nslib.effective",
    "config validate": "nslib.validate",
    "config check-hash": "nslib.validate",
    "config classify": "nslib.classify",
    "secrets": "nslib.secrets",
    "tasks": "adapter:task_store",
    "calendar": "nslib.calendar",
    "code": "adapter:code_host",
    "init": "nslib.apply",
    "type": "nslib.apply",
    "change": "nslib.apply",
    "policy": "nslib.policy",
    "setup": "nslib.setup_todos",
    "steward": "nslib.steward",
    "index": "nslib.index",
    "audit": "nslib.audit",
    "announce": "nslib.announce",
    "plan freeze": "nslib.plans",
    "plan check": "nslib.plans",
    "plan graph": "nslib.plans",
    "factory end-check": "nslib.endcheck",
    "rule check": "nslib.rules",
    "rule suspend": "nslib.rules",
    "rule revoke": "nslib.rules",
    "ask-model": "nslib.other_model",
    "relay": "nslib.relay",
    "host": "nslib.host",
    "triage": "nslib.triage",
    "incident": "nslib.incidents",
    "flow": "nslib.status:flow_cli",
    "releases": "nslib.releases",
    "report daily": "nslib.report",
    "report weekly": "nslib.report",
    "report shown": "nslib.report",
    "report": "stage2",
    "plan": "nslib.plans",
}

# Commands built on top of an adapter's operations, not operations themselves.
ON_TOP = {"tasks": {"from-plan"}, "code": {"merge-check", "capabilities"}}

GLOBALS = {"--root": "root", "--role": "role", "--run": "run", "--now": "now"}


# --------------------------------------------------------------------------
# id (T1's module, glue here)
# --------------------------------------------------------------------------

def id_cli(argv, ctx):
    from nslib import ids
    if len(argv) != 2 or argv[0] != "new":
        raise UsageError("usage: id new <role>")
    return {"id": ids.new_id(argv[1], now=ctx.now)}


# --------------------------------------------------------------------------
# Adapters
# --------------------------------------------------------------------------

def run_adapter(role, command, argv, ctx):
    from nslib import adapters
    if not argv:
        raise UsageError(f"{command} needs a subcommand")
    sub = argv[0]
    if (command, sub) == ("tasks", "migrate"):
        name, argv = migrate_target(argv)
    else:
        name = adapters.name_for(ctx, role, option(argv, "--factory"))
    folder = adapters.find(role, name)
    man = adapters.manifest(folder)
    known = sub in ON_TOP.get(command, set()) or adapters.has_operation(man, sub.replace("-", "_"))
    module = adapters.load(folder)
    # A store with commands of its own (start, confirm, migrate, ...) names them in ON_TOP (docs/cli.md, "tasks").
    if not known and sub not in getattr(module, "ON_TOP", ()):
        raise NotEnabled(f"{name} has no {sub.replace('-', '_')} operation; use the fallback in docs/adapters.md")
    ctx.adapter = man
    ctx.adapter_dir = folder
    gate = from_plan_gate(argv, ctx) if (command, sub) == ("tasks", "from-plan") else None
    out = module.cli(argv, ctx)
    if gate is not None and isinstance(out, dict):
        out.update(gate)
    return out


def option(argv, flag):
    """The value after ``flag``, or None."""
    i = argv.index(flag) if flag in argv else len(argv)
    return argv[i + 1] if i + 1 < len(argv) else None


def migrate_target(argv):
    """(store name, argv without --to): ``tasks migrate`` runs in the store it copies into, not the chosen one."""
    from nslib import records
    to = option(argv, "--to")
    if not to:
        raise UsageError("tasks migrate needs --to STORE")
    i = argv.index("--to")
    return records.check_name(to, "adapter"), argv[:i] + argv[i + 2:]


def from_plan_gate(argv, ctx):
    """The card plan approval gate (card-plans D2), run in the core before any task store adapter's
    ``tasks from-plan``, so no adapter can skip it. It fails closed: without a readable ``--factory``,
    ``--plan``, ``--slug`` and ``--version`` it stops the command itself (exit 2, or 4 for a missing
    plan file) and the adapter is never called. Refuses (exit 3) a card plan that needs the owner's
    approval and has no matching approval event; a card plan with no task table under ``## Tasks``
    always needs that approval, since its sizes can't be read. Returns the gate's result fields
    (``approval_needed``, ``approval``) for the adapter's result, or None for a plan approved by merge."""
    import argparse
    from nslib import NotFound, plans
    p = argparse.ArgumentParser(prog="tasks from-plan", add_help=False, exit_on_error=False)
    for opt in ("--factory", "--plan", "--slug", "--version"):
        p.add_argument(opt)
    try:
        a, _ = p.parse_known_args(argv[1:])
    except argparse.ArgumentError as exc:
        raise UsageError(f"tasks from-plan: {exc}") from None
    missing = [o for o in ("factory", "plan", "slug", "version") if not getattr(a, o)]
    if missing:
        raise UsageError(f"tasks from-plan needs {', '.join('--' + m for m in missing)}")
    try:
        version = int(a.version)
    except ValueError:
        raise UsageError(f"--version must be a whole number, not {a.version!r}") from None
    if not Path(a.plan).is_file():
        raise NotFound(f"no such plan file: {a.plan}")
    rows = plans.read_task_table(Path(a.plan).read_text(encoding="utf-8"))
    return plans.card_plan_gate(ctx.root, a.factory, a.plan, a.slug, version, rows)


# --------------------------------------------------------------------------
# Dispatch
# --------------------------------------------------------------------------

def resolve(command, sub):
    target = TABLE.get(f"{command} {sub}") or TABLE.get(command)
    if target is None:
        raise UsageError(f"unknown command {command!r}")
    return target


def call(target, command, argv, ctx):
    kind, _, fn = target.partition(":")
    if kind == "stage2":
        raise NotEnabled(f"{command} comes with stage 2")
    if kind == "builtin":
        return globals()[fn](argv, ctx)
    if kind == "adapter":
        return run_adapter(fn, command, argv, ctx)
    try:
        module = importlib.import_module(kind)
    except ModuleNotFoundError as exc:
        if exc.name == kind:
            raise NotEnabled(f"{command}: {kind} is not built yet") from None
        raise
    func = getattr(module, fn or "cli", None)
    if func is None:
        raise NotEnabled(f"{command}: {kind} has no {fn or 'cli'}()")
    return func(argv, ctx)


def parse_globals(argv):
    opts = {"root": os.environ.get("NS_ROOT") or "./nightshift", "role": os.environ.get("NS_ROLE"),
            "run": os.environ.get("NS_RUN"), "now": None}
    i = 0
    while i < len(argv) and argv[i].startswith("--"):
        flag, eq, value = argv[i].partition("=")
        if flag not in GLOBALS:
            raise UsageError(f"unknown option {flag} before the command")
        if not eq:
            if i + 1 >= len(argv):
                raise UsageError(f"{flag} needs a value")
            value = argv[i + 1]
            i += 1
        opts[GLOBALS[flag]] = value
        i += 1
    if opts["now"]:
        from nslib.records import parse_time
        opts["now"] = parse_time(opts["now"]).astimezone(timezone.utc)
    else:
        opts["now"] = datetime.now(timezone.utc)
    return opts, argv[i:]


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = {"ok": True, "command": ""}
    code = 0
    root = None
    try:
        opts, rest = parse_globals(argv)
        root = opts["root"]
        if not rest:
            raise UsageError("usage: ns.py [--root PATH] [--role ROLE] [--run ID] <command> ...")
        command, args = rest[0], rest[1:]
        sub = args[0] if args else ""
        out["command"] = f"{command} {sub}".strip() if not sub.startswith("-") else command
        ctx = SimpleNamespace(root=Path(opts["root"]), role=opts["role"], run=opts["run"],
                              now=opts["now"], command=out["command"])
        result = call(resolve(command, sub), command, args, ctx)
        out.update(result or {})
        out["ok"], out["command"] = True, out["command"]
    except NsError as exc:
        code = exc.code
        extra = getattr(exc, "result", None) or getattr(exc, "fields", None) or {}
        out.update({"ok": False, **extra, "error": {"code": exc.name, "message": str(exc)}})
    except Exception as exc:  # a bug: report it in the same shape
        code = NsError.code
        out.update({"ok": False, "error": {"code": NsError.name, "message": f"{type(exc).__name__}: {exc}"}})
    if not out["ok"]:
        _hide_root(out, root)
    print(json.dumps(out, ensure_ascii=False, default=str))
    return code


def _hide_root(out, root):
    """Show paths in an error relative to the nightshift root, never as absolute paths."""
    if not root:
        return
    prefixes = sorted({str(Path(root).resolve()) + os.sep, str(Path(root)) + os.sep}, key=len, reverse=True)

    def strip(value):
        if isinstance(value, str):
            for p in prefixes:
                value = value.replace(p, "")
            return value
        if isinstance(value, list):
            return [strip(v) for v in value]
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items()}
        return value

    out.update(strip({k: v for k, v in out.items() if k not in ("ok", "command")}))


if __name__ == "__main__":
    sys.exit(main())
