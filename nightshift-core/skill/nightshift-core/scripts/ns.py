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
import importlib.util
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
    "hash": "builtin:hash_cli",
    "record": "nslib.records",
    "ledger": "nslib.ledger",
    "number": "nslib.numbers",
    "status": "nslib.status",
    "agents": "nslib.status:agents_cli",
    "effect": "nslib.effects",
    "config effective": "nslib.effective",
    "config validate": "nslib.validate",
    "config check-hash": "nslib.validate",
    "config classify": "nslib.classify",
    "secrets": "nslib.secrets",
    "tasks": "adapter:task_store",
    "code": "adapter:code_host",
    "init": "nslib.apply",
    "type": "nslib.apply",
    "change": "nslib.apply",
    "policy": "nslib.policy",
    "setup": "nslib.setup_todos",
    "steward": "nslib.steward",
    "index": "nslib.index",
    "announce": "stage2",
    "flow": "stage2",
    "releases": "stage2",
    "report": "stage2",
    "plan": "stage2",
}

# Commands built on top of an adapter's operations, not operations themselves.
ON_TOP = {"tasks": {"from-plan"}, "code": {"merge-check", "capabilities"}}

GLOBALS = {"--root": "root", "--role": "role", "--run": "run", "--now": "now"}


# --------------------------------------------------------------------------
# id and hash (T1's modules, glue here)
# --------------------------------------------------------------------------

def id_cli(argv, ctx):
    from nslib import ids
    if len(argv) != 2 or argv[0] != "new":
        raise UsageError("usage: id new <role>")
    return {"id": ids.new_id(argv[1], now=ctx.now)}


def hash_cli(argv, ctx):
    from nslib import hashing
    if argv[:1] == ["--tree"]:
        if len(argv) != 2:
            raise UsageError("usage: hash --tree <dir>")
        d = Path(argv[1])
        if not d.is_dir():
            raise NotFound(f"no such folder: {argv[1]}")
        h = hashing.digest_tree(d)
    else:
        if len(argv) != 1:
            raise UsageError("usage: hash <path>|-")
        if argv[0] == "-":
            h = hashing.digest(sys.stdin.buffer.read())
        else:
            p = Path(argv[0])
            if not p.is_file():
                raise NotFound(f"no such file: {argv[0]}")
            h = hashing.digest_file(p)
    return {"hash": h, "short": hashing.short(h)}


# --------------------------------------------------------------------------
# Adapters
# --------------------------------------------------------------------------

def adapter_dirs(role):
    skill = SCRIPTS.parent
    return [skill / "adapters" / role, skill.parents[1] / "adapters" / role]


def _adapter_name(role, argv, ctx):
    from nslib import records
    name = None
    if "--factory" in argv:
        i = argv.index("--factory")
        factory = argv[i + 1] if i + 1 < len(argv) else None
        if factory:
            try:
                from nslib import effective
                eff = effective.cli(["effective", "--factory", factory], ctx).get("effective") or {}
                for tool in (eff.get("tools") or {}).values():
                    if isinstance(tool, dict) and tool.get("role") == role and tool.get("adapter"):
                        name = tool["adapter"]
                        break
            except ImportError:
                pass
    if name is None:
        p = Path(ctx.root) / "nightshift.yaml"
        ns = records.parse_yaml(p.read_text(encoding="utf-8")) if p.is_file() else {}
        value = ((ns or {}).get("services") or {}).get(role)
        name = value.get("adapter") if isinstance(value, dict) else value
    if not name:
        raise NotEnabled(f"no {role} adapter chosen in nightshift.yaml services")
    return name


def run_adapter(role, command, argv, ctx):
    from nslib import records
    if not argv:
        raise UsageError(f"{command} needs a subcommand")
    name = _adapter_name(role, argv, ctx)
    folder = next((d / name for d in adapter_dirs(role) if (d / name / "adapter.py").is_file()), None)
    if folder is None:
        raise NotEnabled(f"{role} adapter {name!r} is not installed")
    manifest = {}
    if (folder / "adapter.yaml").is_file():
        manifest = records.parse_yaml((folder / "adapter.yaml").read_text(encoding="utf-8")) or {}
    sub = argv[0]
    if sub not in ON_TOP.get(command, set()):
        op = sub.replace("-", "_")
        if op not in (manifest.get("operations") or []):
            raise NotEnabled(f"{name} has no {op} operation; use the fallback in docs/adapters.md")
    spec = importlib.util.spec_from_file_location(f"ns_adapter_{role}_{name}", folder / "adapter.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    ctx.adapter = manifest
    ctx.adapter_dir = folder
    return module.cli(argv, ctx)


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
    try:
        opts, rest = parse_globals(argv)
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
    print(json.dumps(out, ensure_ascii=False, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
