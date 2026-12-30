"""Effective rules: a factory's pinned type with its factory.yaml on top.

Every rule (the validator, POLICY.md, what a lead may do, an effect's
pre-check) reads the effective definition, never the yaml text
(docs/config.md). This module builds it, hashes it, and reads the files
it needs from the project's ``nightshift/`` folder:

    nightshift.yaml
    principles.md
    factories/<name>/factory.yaml
    factories/<name>/type.lock.yaml
    factories/<name>/type/type.yaml          (+ roles/, its registry file, its principle pack)
    factories/<name>/changes/<id>.md, changes/<id>.md

How factory.yaml combines with the type is read from the ``x-merge``
annotation on each field of the config schemas, never from field names in
code: ``merge`` combines an object key by key (each child by its own
rule), and every other rule replaces the type's value. Which way a change
goes (tighter or looser) is classify.py's job, from the same annotations.

The effective rules of a factory are the merged definition plus one extra
key, ``effects``: the effective effect registry (core entries with the
type registry's tightenings applied, plus the type's own entries). So the
policy hash covers the registry too, and nobody merges it twice.

A change carries the files it proposes in its body, one fenced block per
file, with the file's path relative to ``nightshift/``::

    ```yaml path=factories/website/factory.yaml
    factory: website
    ...
    ```

The ledger's ``change`` event holds its copy of the approved files the same
way. ``files_from_body`` and ``files_to_body`` read and write that form.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import CheckFailed, NotFound, UsageError, records
from .hashing import digest

# --------------------------------------------------------------------------
# Where things are

SKILL = Path(__file__).resolve().parents[2]  # skill/nightshift-core/
CORE = Path(__file__).resolve().parents[4]  # nightshift-core/ in the repo


def _first_dir(*candidates: Path) -> Path:
    for c in candidates:
        if c.is_dir():
            return c
    raise NotFound(f"none of these folders exist: {', '.join(str(c) for c in candidates)}")


def schemas_dir() -> Path:
    """The JSON schemas: packaged in the skill, else the repo's nightshift-core/schemas."""
    return _first_dir(SKILL / "schemas", CORE / "schemas")


def core_registry_dir() -> Path:
    """The core effect registry: packaged in the skill, else the repo's nightshift-core/registry."""
    return _first_dir(SKILL / "registry", CORE / "registry")


def factory_dir(root, factory: str) -> Path:
    return Path(root) / "factories" / factory


# --------------------------------------------------------------------------
# YAML subset: records.py holds the one parser (docs/formats.md). Its errors
# are usage errors; in a config file they are findings, so they become YamlError.


class YamlError(CheckFailed, ValueError):
    """A config file outside the YAML subset, or not YAML at all (exit code 1)."""


def parse_yaml(text: str):
    try:
        return records.parse_yaml(text)
    except (ValueError, UsageError) as e:
        raise YamlError(str(e)) from None


def split_front_matter(text: str) -> tuple[dict, str]:
    try:
        return records.split_front_matter(text)
    except (ValueError, UsageError) as e:
        raise YamlError(str(e)) from None


# --------------------------------------------------------------------------
# Reading files

def read_yaml(path) -> object:
    path = Path(path)
    if not path.is_file():
        raise NotFound(f"missing file: {path}")
    try:
        return parse_yaml(path.read_text(encoding="utf-8"))
    except YamlError as e:
        raise YamlError(f"{path.name}: {e}") from None


def read_yaml_if(path):
    return read_yaml(path) if Path(path).is_file() else None


_FENCE = re.compile(r"^```[A-Za-z0-9_-]*\s+path=(\S+)\s*$")


def files_from_body(body: str) -> dict[str, str]:
    """The files a change (or a ledger change event) carries: {relative path: text}."""
    files: dict[str, str] = {}
    lines = body.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        m = _FENCE.match(lines[i])
        if not m:
            i += 1
            continue
        rel = _safe_rel(m.group(1))
        j = i + 1
        while j < len(lines) and lines[j].rstrip() != "```":
            j += 1
        if j >= len(lines):
            raise UsageError(f"file block for {rel} has no closing ```")
        if rel in files:
            raise UsageError(f"file {rel} given twice")
        files[rel] = "\n".join(lines[i + 1:j]) + "\n"
        i = j + 1
    return files


def files_to_body(files: dict[str, str]) -> str:
    """Write files as fenced blocks, in path order (the inverse of files_from_body)."""
    parts = []
    for rel in sorted(files):
        text = files[rel]
        if "\n```\n" in "\n" + text:
            raise UsageError(f"{rel} holds a line of three backticks; it can't be carried in a block")
        lang = "yaml" if rel.endswith((".yaml", ".yml")) else ("markdown" if rel.endswith(".md") else "text")
        parts.append(f"```{lang} path={_safe_rel(rel)}\n{text.rstrip(chr(10))}\n```\n")
    return "\n".join(parts)


def _safe_rel(rel: str) -> str:
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise UsageError(f"bad file path in a change: {rel!r}")
    return p.as_posix()


def find_change(root, change_id: str) -> Path:
    root = Path(root)
    hits = [root / "changes" / f"{change_id}.md"] + sorted((root / "factories").glob(f"*/changes/{change_id}.md"))
    hits = [h for h in hits if h.is_file()]
    if not hits:
        raise NotFound(f"no change {change_id}")
    return hits[0]


def read_change(root, change_id: str) -> tuple[dict, str, dict[str, str], Path]:
    path = find_change(root, change_id)
    fields, body = split_front_matter(path.read_text(encoding="utf-8"))
    return fields, body, files_from_body(body), path


# Files that make up a project's config; a change overlay works on a copy of them.
_CONFIG_GLOBS = ("nightshift.yaml", "principles.md", "rules/**/*", "context/**/*",
                 "factories/*/factory.yaml", "factories/*/type.lock.yaml",
                 "factories/*/type/**/*", "factories/*/context/**/*", "factories/*/tasks/*.md",
                 "changes/*.md", "factories/*/changes/*.md")


@contextmanager
def overlay(root, change_id: str | None):
    """Yield a root to read from: the project as it is, or a scratch copy with the change applied."""
    if not change_id:
        yield Path(root)
        return
    _, _, files, _ = read_change(root, change_id)
    root = Path(root)
    with tempfile.TemporaryDirectory(prefix="ns-change-") as tmp:
        scratch = Path(tmp) / "nightshift"
        scratch.mkdir()
        for pattern in _CONFIG_GLOBS:
            for src in root.glob(pattern):
                if src.is_file():
                    dst = scratch / src.relative_to(root)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
        # A change that carries a type's type.yaml carries the whole type (/factory new,
        # update type), so it replaces the pinned copy; other type/ files are laid on top.
        for rel in files:
            parts = Path(rel).parts
            if len(parts) == 4 and parts[0] == "factories" and parts[2:] == ("type", "type.yaml"):
                shutil.rmtree(scratch / "factories" / parts[1] / "type", ignore_errors=True)
        for rel, text in files.items():
            dst = scratch / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(text, encoding="utf-8")
        yield scratch


# --------------------------------------------------------------------------
# Schemas and their merge annotations

_SCHEMAS: dict[str, dict] | None = None
BASE = "https://schemas.nightshift.invalid/"


def schemas() -> dict[str, dict]:
    """Every config, record, adapter and registry schema, by $id."""
    global _SCHEMAS
    if _SCHEMAS is None:
        out = {}
        files = list(schemas_dir().rglob("*.json")) + [core_registry_dir() / "effect.schema.json"]
        for p in files:
            if p.is_file():
                s = json.loads(p.read_text(encoding="utf-8"))
                if "$id" in s:
                    out[s["$id"]] = s
        _SCHEMAS = out
    return _SCHEMAS


SCHEMA_IDS = {
    "nightshift": BASE + "schemas/config/nightshift.schema.json",
    "factory": BASE + "schemas/config/factory.schema.json",
    "factory-type": BASE + "schemas/config/factory-type.schema.json",
    "type-lock": BASE + "schemas/config/type-lock.schema.json",
    "effect": BASE + "registry/effect.schema.json",
    "type-registry": BASE + "registry/effect.schema.json#/$defs/type_registry",
}


def resolve(ref: str, base: str) -> tuple[dict, str]:
    """Follow a $ref from a schema whose $id (or retrieval base) is ``base``."""
    from urllib.parse import urldefrag, urljoin

    url, frag = urldefrag(urljoin(base, ref))
    doc = schemas().get(url)
    if doc is None:
        raise NotFound(f"schema not found: {url}")
    node = doc
    for part in [p for p in frag.split("/") if p]:
        node = node[part.replace("~1", "/").replace("~0", "~")]
    return node, url


def annotated(node: dict, base: str) -> tuple[dict, str]:
    """Follow $refs until a node that carries x-merge, or has no $ref left.

    A node with both $ref and x-merge keeps its own x-merge (it wins over
    the target's); its other keywords come from the target.
    """
    seen = 0
    while isinstance(node, dict) and "$ref" in node and "x-merge" not in node:
        node, base = resolve(node["$ref"], base)
        seen += 1
        if seen > 20:
            raise UsageError("schema $ref loop")
    if isinstance(node, dict) and "$ref" in node:
        target, tbase = resolve(node["$ref"], base)
        merged = dict(target)
        merged.update({k: v for k, v in node.items() if k != "$ref"})
        return merged, tbase
    return node, base


def child(node: dict, base: str, key) -> tuple[dict | None, str]:
    """The schema node for one key of an object node (properties, else additionalProperties)."""
    props = node.get("properties", {})
    if key in props:
        return annotated(props[key], base)
    extra = node.get("additionalProperties")
    if isinstance(extra, dict):
        return annotated(extra, base)
    return None, base


def root_node(name: str) -> tuple[dict, str]:
    sid = SCHEMA_IDS[name]
    url = sid.split("#")[0]
    if "#" in sid:
        return resolve(sid, url)
    return schemas()[url], url


# --------------------------------------------------------------------------
# Merging

def merge_value(type_val, fac_val, node: dict | None, base: str):
    """Combine one factory value with the type's, by the field's x-merge rule."""
    if node is None or node.get("x-merge") != "merge":
        return fac_val
    if not isinstance(type_val, dict) or not isinstance(fac_val, dict):
        return fac_val
    out = dict(type_val)
    for key, value in fac_val.items():
        if value is None:
            out.pop(key, None)  # an explicit null removes the type's key
            continue
        sub, sbase = child(node, base, key)
        out[key] = merge_value(type_val.get(key), value, sub, sbase) if key in type_val else value
    return out


def merge_definition(type_def: dict, factory_def: dict) -> dict:
    """type.yaml with factory.yaml on top (docs/config.md, Merge rules)."""
    node, base = root_node("factory-type")
    out = dict(type_def)
    for key, value in (factory_def or {}).items():
        if key == "factory":
            continue
        sub, sbase = child(node, base, key)
        out[key] = merge_value(type_def.get(key), value, sub, sbase) if key in type_def else value
    return out


def core_registry() -> dict[str, dict]:
    out = {}
    for p in sorted((core_registry_dir() / "effects").glob("*.yaml")):
        entry = read_yaml(p)
        if isinstance(entry, dict):
            out[entry.get("name", p.stem)] = entry
    return out


def type_registry(type_dir: Path, type_def: dict) -> dict:
    name = (type_def or {}).get("registry")
    if not name:
        return {}
    data = read_yaml(Path(type_dir) / name)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise YamlError(f"{name}: a type registry is a map of effect names")
    return data


def entry_role(entry: dict) -> str | None:
    """The service role an effect entry acts on: its ``service``, else ``through.role``; None = any factory."""
    return entry.get("service") or (entry.get("through") or {}).get("role")


def service_roles(type_def: dict, rules: dict) -> set[str]:
    """Service roles a factory may use: the type's required and optional services, and its tools' roles."""
    services = type_def.get("services") or {}
    roles = set(services.get("required") or []) | set(services.get("optional") or [])
    roles |= {t["role"] for t in (rules.get("tools") or {}).values() if isinstance(t, dict) and t.get("role")}
    return roles


def merge_registry(core: dict, own: dict, roles: set | None = None) -> dict:
    """Core entries, tightened by the type's entries for core names, plus the type's own entries.

    With ``roles`` (service_roles), a core entry applies only when the factory may
    use the service role it acts on, so a factory with no code host has no merge.
    """
    out = {k: dict(v) for k, v in core.items()
           if roles is None or entry_role(v) is None or entry_role(v) in roles}
    for name, entry in (own or {}).items():
        if name in core and name not in out:
            continue  # a tightening of a core entry this factory doesn't get
        if name in out and isinstance(entry, dict) and "name" not in entry:
            merged = out[name]
            for field in ("pre_check", "verified_when"):
                if entry.get(field):
                    have = [json.dumps(c, sort_keys=True) for c in merged.get(field) or []]
                    merged[field] = list(merged.get(field) or []) + [
                        c for c in entry[field] if json.dumps(c, sort_keys=True) not in have]
            if entry.get("never_auto") is True:
                merged["never_auto"] = True
        elif name not in out:
            out[name] = entry
        # A full entry under a core name is refused by the validator; the core entry stands.
    return out


# --------------------------------------------------------------------------
# The effective rules

def project(root) -> dict:
    data = read_yaml(Path(root) / "nightshift.yaml")
    if not isinstance(data, dict):
        raise YamlError("nightshift.yaml is not a map")
    return data


def factory_parts(root, factory: str) -> dict:
    """The raw pieces of one factory: type.yaml, factory.yaml, lock, type registry, folder."""
    fdir = factory_dir(root, factory)
    if not fdir.is_dir():
        raise NotFound(f"no factory {factory!r} (factories/{factory}/)")
    tdir = fdir / "type"
    type_def = read_yaml(tdir / "type.yaml")
    fac = read_yaml(fdir / "factory.yaml")
    if not isinstance(type_def, dict):
        raise YamlError(f"factories/{factory}/type/type.yaml is not a map")
    if not isinstance(fac, dict):
        raise YamlError(f"factories/{factory}/factory.yaml is not a map")
    return {
        "dir": fdir,
        "type_dir": tdir,
        "type": type_def,
        "factory": fac,
        "lock": read_yaml_if(fdir / "type.lock.yaml"),
        "type_registry": type_registry(tdir, type_def),
    }


def rules_hash(rules: dict) -> str:
    """The policy hash: the one digest over the rules as canonical JSON."""
    return digest(json.dumps(rules, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def effective(root, factory: str | None = None, change: str | None = None) -> tuple[dict, str]:
    """(rules, hash). factory None = the project's rules (nightshift.yaml).

    With ``change``, the change's files are applied on top first.
    """
    with overlay(root, change) as r:
        if factory is None:
            rules = project(r)
        else:
            parts = factory_parts(r, factory)
            rules = merge_definition(parts["type"], parts["factory"])
            rules["effects"] = merge_registry(core_registry(), parts["type_registry"],
                                              service_roles(parts["type"], rules))
    return rules, rules_hash(rules)


def policy_hash(root, factory: str | None = None) -> str:
    """The hash of the rules in force, stamped on every ledger event."""
    return effective(root, factory)[1]


# --------------------------------------------------------------------------
# Command line: config effective

def _ctx(ctx, name, default=None):
    if isinstance(ctx, dict):
        return ctx.get(name, default)
    return getattr(ctx, name, default)


def take(argv: list[str], flag: str, has_value: bool = True):
    """Pop ``flag`` (and its value) from argv; return the value, True, or None."""
    if flag not in argv:
        return None
    k = argv.index(flag)
    if not has_value:
        del argv[k]
        return True
    if k + 1 >= len(argv):
        raise UsageError(f"{flag} needs a value")
    value = argv[k + 1]
    del argv[k:k + 2]
    return value


def no_more(argv: list[str]):
    if argv:
        raise UsageError(f"unexpected arguments: {' '.join(argv)}")


def cli(argv: list[str], ctx) -> dict:
    """``config effective --factory NAME [--change ID]``."""
    argv = list(argv)
    if not argv or argv[0] != "effective":
        raise UsageError("usage: config effective --factory NAME [--change ID]")
    argv = argv[1:]
    factory = take(argv, "--factory")
    change = take(argv, "--change")
    no_more(argv)
    if not factory:
        raise UsageError("config effective needs --factory")
    rules, h = effective(_ctx(ctx, "root", "nightshift"), factory, change)
    return {"effective": rules, "hash": h}
