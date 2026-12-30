"""Finding and loading adapters: the one loader, used by ns.py and effects.py.

An adapter lives in ``adapters/<role>/<name>/`` with ``adapter.yaml`` (its
manifest, docs/adapters.md) and ``adapter.py`` (which exposes
``cli(argv, ctx)``). The name comes from the factory's config (a ``tools``
entry for that role with ``adapter`` set), else from nightshift.yaml
``services.<role>``. The skill's own ``adapters/`` is searched first, then
the repo's ``nightshift-core/adapters/``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from . import NotEnabled, records

SKILL_DIR = records.SKILL_DIR


def search_dirs(role: str) -> list[Path]:
    return [SKILL_DIR / "adapters" / role, records.CORE_DIR / "adapters" / role]


def name_for(ctx, role: str, factory: str | None = None) -> str:
    """The adapter name for a service role, for a factory or the project. Exit 9 if none is chosen."""
    if factory:
        records.check_name(factory, "factory")
        try:
            from . import effective
        except ImportError:
            effective = None
        if effective is not None:
            eff = effective.cli(["effective", "--factory", factory], ctx).get("effective") or {}
            for tool in (eff.get("tools") or {}).values():
                if isinstance(tool, dict) and tool.get("role") == role and tool.get("adapter"):
                    return tool["adapter"]
    p = Path(ctx.root) / "nightshift.yaml"
    ns = records.parse_yaml(p.read_text(encoding="utf-8")) if p.is_file() else {}
    value = ((ns or {}).get("services") or {}).get(role)
    name = value.get("adapter") if isinstance(value, dict) else value
    if not name:
        raise NotEnabled(f"no {role} adapter chosen in nightshift.yaml services")
    return records.check_name(name, "adapter")


def find(role: str, name: str) -> Path:
    """The adapter's folder. Exit 9 if it isn't installed."""
    for d in search_dirs(role):
        if (d / name / "adapter.py").is_file():
            return d / name
    raise NotEnabled(f"{role} adapter {name!r} is not installed")


def manifest(folder: Path) -> dict:
    p = Path(folder) / "adapter.yaml"
    return (records.parse_yaml(p.read_text(encoding="utf-8")) or {}) if p.is_file() else {}


def has_operation(man: dict, operation: str) -> bool:
    return operation in (man.get("operations") or [])


def load(folder: Path):
    """Import ``adapter.py`` from the folder as a module."""
    folder = Path(folder)
    spec = importlib.util.spec_from_file_location(
        f"ns_adapter_{folder.parent.name}_{folder.name}", folder / "adapter.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def resolve(ctx, role: str, factory: str | None = None):
    """(name, folder, manifest, module) for a role's adapter."""
    name = name_for(ctx, role, factory)
    folder = find(role, name)
    return name, folder, manifest(folder), load(folder)
