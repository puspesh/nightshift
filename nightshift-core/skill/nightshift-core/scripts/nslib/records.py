"""Records: the YAML-subset parser, front matter, and writing and checking records.

One parser for every file nightshift reads (records, config, registry), so
there is one definition of the subset (docs/formats.md, "How a record is
stored"): ``key: value`` lines, scalars, flow lists and maps, block lists,
nested maps by indentation, and ``#`` comments. No anchors, tags or
multi-line strings.

Records are markdown with front matter. ``record write`` makes the id,
stamps the fields every record has, checks the required fields from the
record's JSON schema, writes the file with the id in its name and never
overwrites. The checkpoint is the one record rewritten in place, guarded by
the role's lead number (docs/cli.md, "record").

Library functions other modules use:
- parse_yaml, dump_yaml, split_front_matter, join_front_matter, read
- parse_sets, load_input: the ``--from`` / ``--set`` options
- schema, missing_fields: required-field check from a schema
- role_kind, load_agents: who a role is (agents.json)
- skill_version, now_iso, write_json_if_changed, rel
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets as _secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from . import CheckFailed, NotFound, Refused, UsageError, hashing, ids

SCRIPTS = Path(__file__).resolve().parents[1]
SKILL_DIR = SCRIPTS.parent
CORE_DIR = SKILL_DIR.parents[1]  # nightshift-core/ in the repo
DEFAULT_SKILL_VERSION = "0.1.0"
CHECKPOINT_MAX = 4096
GENERIC_KINDS = ("orchestrator", "steward", "validator", "triage", "lead", "worker", "reviewer")
LONG_RUNNING = ("lead", "steward", "orchestrator")


# --------------------------------------------------------------------------
# YAML subset
# --------------------------------------------------------------------------

class YamlError(UsageError, ValueError):
    """Text outside the YAML subset (exit code 2)."""


_INT = re.compile(r"^[-+]?\d+$")
_FLOAT = re.compile(r"^[-+]?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?$")
_BOOL = {"true": True, "false": False, "yes": True, "no": False, "on": True, "off": False}
_NULL = {"null", "~", ""}


def _strip_comment(line: str) -> str:
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                if quote == "'" and line[i + 1 : i + 2] == "'":
                    continue
                quote = None
            elif ch == "\\" and quote == '"':
                continue
        elif ch in "\"'" and (i == 0 or line[i - 1] in " [{,:-"):
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


def _scalar(text: str):
    s = text.strip()
    if s in _NULL:
        return None
    if s[0] == '"':
        if len(s) < 2 or s[-1] != '"':
            raise YamlError(f"unclosed quote: {text!r}")
        try:
            return json.loads(s)
        except ValueError as exc:
            raise YamlError(f"bad double-quoted string {text!r}: {exc}") from None
    if s[0] == "'":
        if len(s) < 2 or s[-1] != "'":
            raise YamlError(f"unclosed quote: {text!r}")
        return s[1:-1].replace("''", "'")
    if s[0] in "&*!|>":
        raise YamlError(f"outside the YAML subset (anchors, tags, multi-line): {text!r}")
    low = s.lower()
    if low in _BOOL:
        return _BOOL[low]
    if _INT.match(s):
        return int(s)
    if _FLOAT.match(s):
        return float(s)
    return s


class _Flow:
    """Recursive descent over a flow value: [a, b], {k: v}, nested."""

    def __init__(self, text: str):
        self.s = text
        self.i = 0

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t":
            self.i += 1

    def value(self, stops: str):
        self.ws()
        if self.i >= len(self.s):
            raise YamlError(f"unexpected end of flow value: {self.s!r}")
        ch = self.s[self.i]
        if ch == "[":
            return self.seq()
        if ch == "{":
            return self.mapping()
        if ch in "\"'":
            return _scalar(self.quoted())
        start = self.i
        while self.i < len(self.s) and self.s[self.i] not in stops:
            if self.s[self.i] == ":" and ":" in stops and self.s[self.i + 1 : self.i + 2] in (" ", ",", "}", ""):
                break
            self.i += 1
        return _scalar(self.s[start : self.i])

    def quoted(self) -> str:
        q = self.s[self.i]
        start = self.i
        self.i += 1
        while self.i < len(self.s):
            ch = self.s[self.i]
            if q == '"' and ch == "\\":
                self.i += 2
                continue
            if ch == q:
                if q == "'" and self.s[self.i + 1 : self.i + 2] == "'":
                    self.i += 2
                    continue
                self.i += 1
                return self.s[start : self.i]
            self.i += 1
        raise YamlError(f"unclosed quote: {self.s!r}")

    def expect(self, ch: str):
        self.ws()
        if self.i >= len(self.s) or self.s[self.i] != ch:
            raise YamlError(f"expected {ch!r} in {self.s!r}")
        self.i += 1

    def seq(self):
        self.expect("[")
        out = []
        self.ws()
        if self.s[self.i : self.i + 1] == "]":
            self.i += 1
            return out
        while True:
            out.append(self.value(",]"))
            self.ws()
            if self.s[self.i : self.i + 1] == ",":
                self.i += 1
                self.ws()
                if self.s[self.i : self.i + 1] == "]":
                    self.i += 1
                    return out
                continue
            self.expect("]")
            return out

    def mapping(self):
        self.expect("{")
        out = {}
        self.ws()
        if self.s[self.i : self.i + 1] == "}":
            self.i += 1
            return out
        while True:
            key = self.value(":,}")
            self.expect(":")
            out[_key(key)] = self.value(",}")
            self.ws()
            if self.s[self.i : self.i + 1] == ",":
                self.i += 1
                continue
            self.expect("}")
            return out


def _key(k):
    if isinstance(k, (dict, list)) or k is None:
        raise YamlError(f"bad key: {k!r}")
    return k if isinstance(k, str) else str(k).lower() if isinstance(k, bool) else str(k)


def _value(text: str):
    s = text.strip()
    if s[:1] in ("[", "{"):
        f = _Flow(s)
        v = f.value("")
        f.ws()
        if f.i != len(s):
            raise YamlError(f"text after flow value: {text!r}")
        return v
    return _scalar(s)


def _split_key(content: str):
    """Return (key, rest) if content is ``key: value`` or ``key:``, else None."""
    if content[:1] in "\"'":
        f = _Flow(content)
        raw = f.quoted()
        after = content[f.i :]
        if after.startswith(":") and (len(after) == 1 or after[1] in " \t"):
            return _scalar(raw), after[1:].strip()
        return None
    if content[:1] in "[{":
        return None
    m = re.search(r":(\s|$)", content)
    if not m:
        return None
    return content[: m.start()].strip(), content[m.end() :].strip()


def parse_yaml(text: str):
    """Parse text in the YAML subset into dicts, lists and scalars."""
    lines = []
    for n, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise YamlError(f"line {n}: tabs are not allowed for indentation")
        stripped = _strip_comment(raw)
        if not stripped.strip():
            continue
        if stripped.strip() in ("---", "..."):
            continue
        indent = len(stripped) - len(stripped.lstrip(" "))
        lines.append([indent, stripped.strip(), n])
    if not lines:
        return None
    if len(lines) == 1 and _split_key(lines[0][1]) is None and not _is_item(lines[0][1]):
        return _value(lines[0][1])
    value, i = _block(lines, 0, lines[0][0])
    if i != len(lines):
        raise YamlError(f"line {lines[i][2]}: unexpected indentation")
    return value


def _is_item(content: str) -> bool:
    return content == "-" or content.startswith("- ")


def _block(lines, i, indent):
    if _is_item(lines[i][1]):
        return _seq(lines, i, indent)
    return _map(lines, i, indent)


def _child(lines, i, indent):
    """Value of a key or item with nothing after it on its line."""
    if i < len(lines) and lines[i][0] > indent:
        return _block(lines, i, lines[i][0])
    return None, i


def _map(lines, i, indent):
    out = {}
    while i < len(lines) and lines[i][0] == indent and not _is_item(lines[i][1]):
        _, content, n = lines[i]
        kv = _split_key(content)
        if kv is None:
            raise YamlError(f"line {n}: expected 'key: value', got {content!r}")
        key, rest = kv
        key = _key(key)
        if key in out:
            raise YamlError(f"line {n}: key {key!r} given twice")
        i += 1
        if rest:
            out[key] = _value(rest)
        elif i < len(lines) and lines[i][0] == indent and _is_item(lines[i][1]):
            out[key], i = _seq(lines, i, indent)  # list at the key's own indent
        else:
            out[key], i = _child(lines, i, indent)
    if i < len(lines) and lines[i][0] > indent:
        raise YamlError(f"line {lines[i][2]}: unexpected indentation")
    return out, i


def _seq(lines, i, indent):
    out = []
    while i < len(lines) and lines[i][0] == indent and _is_item(lines[i][1]):
        _, content, n = lines[i]
        rest = content[1:]
        body = rest.strip()
        if not body:
            i += 1
            value, i = _child(lines, i, indent)
            out.append(value)
            continue
        col = indent + 1 + (len(rest) - len(rest.lstrip(" ")))
        if _split_key(body) is not None or _is_item(body):
            lines[i] = [col, body, n]  # the item's first line opens a nested block
            value, i = _block(lines, i, col)
            out.append(value)
        else:
            out.append(_value(body))
            i += 1
    return out, i


_PLAIN_OK = re.compile(r"^[A-Za-z_./@$%^&*()=+~<>?!\\][^\n]*$")


def _needs_quote(s: str) -> bool:
    if s == "" or s != s.strip():
        return True
    if not _PLAIN_OK.match(s) or s[0] in "&*!|>%@`":
        return True
    if ": " in s or " #" in s or s.endswith(":") or "\n" in s or "\t" in s:
        return True
    if s.lower() in _BOOL or s.lower() in _NULL or _INT.match(s) or _FLOAT.match(s):
        return True
    return False


def _dump_scalar(v) -> str:
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, (int, float)):
        return json.dumps(v)
    s = str(v)
    return json.dumps(s, ensure_ascii=False) if _needs_quote(s) else s


def _dump_flow(v) -> str:
    if isinstance(v, list):
        return "[" + ", ".join(_dump_flow(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{_dump_scalar(k)}: {_dump_flow(x)}" for k, x in v.items()) + "}"
    s = _dump_scalar(v)
    if isinstance(v, str) and s == v and any(c in v for c in ",[]{}"):
        s = json.dumps(v, ensure_ascii=False)
    return s


def _simple(v) -> bool:
    return not isinstance(v, (dict, list))


def _dump(v, indent: int) -> list[str]:
    pad = " " * indent
    out = []
    if isinstance(v, dict):
        for k, x in v.items():
            key = _dump_scalar(str(k))
            if isinstance(x, dict) and x:
                out.append(f"{pad}{key}:")
                out.extend(_dump(x, indent + 2))
            elif isinstance(x, list) and x and not all(_simple(e) for e in x):
                out.append(f"{pad}{key}:")
                out.extend(_dump(x, indent + 2))
            else:
                out.append(f"{pad}{key}: {_dump_flow(x)}")
        return out
    if isinstance(v, list):
        for x in v:
            if isinstance(x, dict) and x:
                sub = _dump(x, indent + 2)
                sub[0] = f"{pad}- " + sub[0][indent + 2 :]
                out.extend(sub)
            elif isinstance(x, list) and x and not all(_simple(e) for e in x):
                out.append(f"{pad}-")
                out.extend(_dump(x, indent + 2))
            else:
                out.append(f"{pad}- {_dump_flow(x)}")
        return out
    return [pad + _dump_flow(v)]


def dump_yaml(obj) -> str:
    """Write a dict (or list) in the YAML subset; parse_yaml reads it back unchanged."""
    if not isinstance(obj, (dict, list)):
        return _dump_flow(obj) + "\n"
    if not obj:
        return ("{}" if isinstance(obj, dict) else "[]") + "\n"
    return "\n".join(_dump(obj, 0)) + "\n"


def split_front_matter(text: str) -> tuple[dict, str]:
    """Split a record into (front matter fields, body). No front matter gives ({}, text)."""
    if text.startswith("\ufeff"):
        text = text[1:]
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n") and text.strip() != "---":
        return {}, text
    end = re.search(r"^---[ \t]*$", text[4:], re.M)
    if not end:
        raise YamlError("front matter has no closing '---' line")
    head = text[4 : 4 + end.start()]
    body = text[4 + end.end() :]
    for _ in range(2):  # the line break after '---', then the blank line join_front_matter adds
        if body.startswith("\n"):
            body = body[1:]
    fields = parse_yaml(head)
    if fields is None:
        fields = {}
    if not isinstance(fields, dict):
        raise YamlError("front matter must be a map of fields")
    return fields, body


def join_front_matter(fields: dict, body: str = "") -> str:
    text = "---\n" + dump_yaml(fields) + "---\n"
    if body:
        text += "\n" + body.lstrip("\n")
        if not text.endswith("\n"):
            text += "\n"
    return text


class BadRecord(CheckFailed):
    """A record file that can't be read: broken front matter, or not UTF-8 (exit 1).

    Records may be written by hand, so this names the file instead of
    looking like a usage error. ``result`` carries the path.
    """


def read(path) -> tuple[dict, str]:
    """Read a record file: (front matter fields, body). Raises BadRecord naming the file."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise NotFound(f"no such file: {path}") from None
    except UnicodeDecodeError as exc:
        err = BadRecord(f"{path}: not UTF-8 text ({exc.reason})")
        err.result = {"path": str(path)}
        raise err from None
    try:
        return split_front_matter(text)
    except YamlError as exc:
        err = BadRecord(f"{path}: {exc}")
        err.result = {"path": str(path)}
        raise err from None


# --------------------------------------------------------------------------
# Small shared helpers
# --------------------------------------------------------------------------

def make_ctx(root, role=None, run=None, now=None, command=""):
    """A context like the one ns.py passes to every module's cli()."""
    if now is None:
        now = datetime.now(timezone.utc)
    return SimpleNamespace(root=Path(root), role=role, run=run, now=now, command=command)


def now_iso(ctx) -> str:
    return ctx.now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: str) -> datetime:
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise UsageError(f"not an ISO 8601 time: {value!r}") from None
    if t.tzinfo is None:
        raise UsageError(f"time needs an offset or Z: {value!r}")
    return t


def rel(ctx, path) -> str:
    return Path(path).resolve().relative_to(Path(ctx.root).resolve()).as_posix()


def check_name(value, what: str, pattern=None) -> str:
    """A factory, area or other name that becomes part of a path: refuse anything else (exit 2)."""
    pattern = pattern or (FACTORY_RE if what == "factory" else NAME_RE)
    if not isinstance(value, str) or not pattern.match(value):
        raise UsageError(f"{what} {value!r} is not a valid name")
    return value


def check_id(value, what: str = "id") -> str:
    if not isinstance(value, str) or not ids.is_id(value):
        raise UsageError(f"{what} {value!r} is not a nightshift id")
    return value


def need_role(ctx) -> str:
    if not ctx.role:
        raise UsageError("this command writes: give --role (or set NS_ROLE)")
    return ids.check_role(ctx.role)


def skill_version() -> str:
    """The core skill version: VERSION in the skill, else in the repo, else the default."""
    for p in (SKILL_DIR / "VERSION", CORE_DIR / "VERSION"):
        if p.is_file():
            v = p.read_text(encoding="utf-8").strip()
            if re.match(r"^\d+\.\d+\.\d+$", v):
                return v
    return DEFAULT_SKILL_VERSION


def parse_sets(items) -> dict:
    """``--set key=value`` options. A value in JSON form is parsed as JSON."""
    out = {}
    for item in items or []:
        if "=" not in item:
            raise UsageError(f"--set needs key=value, got {item!r}")
        key, value = item.split("=", 1)
        key = key.strip()
        if not re.match(r"^[a-z_][a-z0-9_]*$", key):
            raise UsageError(f"bad field name {key!r}")
        v = value.strip()
        if v[:1] in "[{\"" or v in ("true", "false", "null") or _INT.match(v) or _FLOAT.match(v):
            try:
                value = json.loads(v)
            except ValueError:
                raise UsageError(f"--set {key}: not valid JSON: {value!r}") from None
        out[key] = value
    return out


def load_input(from_path, sets) -> tuple[dict, str]:
    """Fields and body from ``--from FILE`` (or ``-`` for stdin), then ``--set`` on top."""
    fields, body = {}, ""
    if from_path:
        if from_path == "-":
            text = sys.stdin.read()
        else:
            try:
                text = Path(from_path).read_text(encoding="utf-8")
            except FileNotFoundError:
                raise NotFound(f"no such file: {from_path}") from None
        fields, body = split_front_matter(text)
    fields.update(parse_sets(sets))
    return fields, body


def write_json_if_changed(path, data: dict, ctx) -> bool:
    """Rewrite a status file only if its content (apart from written_at) changed.

    The new file is written beside it and renamed into place, so a reader
    never sees half a file. Returns True if it wrote.
    """
    path = Path(path)
    body = {k: v for k, v in data.items() if k not in ("skill", "written_at")}
    if path.is_file():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            if {k: v for k, v in old.items() if k not in ("skill", "written_at")} == body:
                return False
        except ValueError:
            pass
    out = {"skill": skill_version(), "written_at": now_iso(ctx), **body}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{_secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return True


def read_json(path, default=None):
    path = Path(path)
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise CheckFailed(f"{path.name} is not valid JSON: {exc}") from None


ENDED = "archived"  # agents.json state of an agent that has ended (`agents end`)


def load_agents(root, include_ended: bool = False) -> list[dict]:
    """Agents in status/agents.json. An ended agent holds no role, so it is left out
    unless ``include_ended`` (for counting starts, and for writing the file back)."""
    data = read_json(Path(root) / "status" / "agents.json", {"agents": []})
    agents = list(data.get("agents") or [])
    return agents if include_ended else [a for a in agents if a.get("state") != ENDED]


def find_agent(root, role):
    for a in load_agents(root):
        if a.get("role") == role:
            return a
    return None


NAMED_KINDS = ("orchestrator", "steward")  # one per project: the role of that name, and only it


def role_kind(root, role):
    """A role's generic kind.

    The orchestrator and the steward are the roles of those names; any other
    role's kind comes from agents.json (never orchestrator or steward), else
    from its name if that is a generic kind.
    """
    if role in NAMED_KINDS:
        return role
    a = find_agent(root, role)
    if a and a.get("kind") and a["kind"] not in NAMED_KINDS:
        return a["kind"]
    return role if role in GENERIC_KINDS else None


# --------------------------------------------------------------------------
# Schemas and the required-field check
# --------------------------------------------------------------------------

_SCHEMAS: dict = {}


def schema_dirs():
    return [SKILL_DIR / "schemas", CORE_DIR / "schemas"]


def schema(name: str, group: str = "records") -> dict:
    """Load ``schemas/<group>/<name>.json`` from the skill, else from the repo."""
    key = (group, name)
    if key not in _SCHEMAS:
        for d in schema_dirs():
            p = d / group / f"{name}.json"
            if p.is_file():
                _SCHEMAS[key] = json.loads(p.read_text(encoding="utf-8"))
                break
        else:
            raise NotFound(f"no schema {group}/{name}.json")
    return _SCHEMAS[key]


def common_pattern(name: str) -> "re.Pattern":
    """A pattern from schemas/records/common.json, so each pattern is written once."""
    return re.compile(schema("common")["$defs"][name]["pattern"])


FACTORY_RE = common_pattern("factory_name")
NAME_RE = common_pattern("name")
TASK_ID_RE = common_pattern("task_id")


def _matches(cond: dict, fields: dict) -> bool:
    """Does ``fields`` meet an ``if`` made of const/enum properties and required?"""
    for k in cond.get("required", []):
        if k not in fields:
            return False
    for k, rule in (cond.get("properties") or {}).items():
        if k not in fields:
            continue
        v = fields[k]
        if "const" in rule and v != rule["const"]:
            return False
        if "enum" in rule and v not in rule["enum"]:
            return False
    return True


def _resolve(node: dict, sch: dict, group: str):
    """Follow $refs. Returns (node, the schema file it is in), so nested refs resolve there."""
    while node.get("$ref"):
        file, _, frag = node["$ref"].partition("#")
        if file:
            sch = schema(file[:-5], group)
        target = sch
        for part in [p for p in frag.split("/") if p]:
            target = target[part]
        node = target
    return node, sch


def _required(node: dict, sch: dict, group: str, fields: dict) -> list[str]:
    node, sch = _resolve(node, sch, group)
    need = list(node.get("required", []))
    for sub in node.get("allOf", []):
        need += _required(sub, sch, group, fields)
    if "if" in node:
        branch = "then" if _matches(node["if"], fields) else "else"
        need += _required(node.get(branch, {}), sch, group, fields)
    for key in ("oneOf", "anyOf"):
        options = node.get(key)
        if options and all(set(o) <= {"required"} for o in options):
            if not any(all(f in fields for f in o["required"]) for o in options):
                need.append(" or ".join("+".join(o["required"]) for o in options))
            elif key == "oneOf" and sum(all(f in fields for f in o["required"]) for o in options) > 1:
                need.append("only one of " + ", ".join("+".join(o["required"]) for o in options))
    return need


def _allowed(node, sch, group):
    """Values a top-level property allows, if the schema lists them (enum, const, or null)."""
    node, sch = _resolve(node, sch, group)
    if "enum" in node:
        return list(node["enum"])
    if "const" in node:
        return [node["const"]]
    if "anyOf" in node or "oneOf" in node:
        out = []
        for sub in node.get("anyOf", node.get("oneOf")):
            sub, sub_sch = _resolve(sub, sch, group)
            if sub.get("type") == "null":
                out.append(None)
                continue
            vals = _allowed(sub, sub_sch, group)
            if vals is None:
                return None
            out += vals
        return out
    return None


def bad_values(name: str, fields: dict, group: str = "records") -> list[str]:
    """Top-level fields whose value isn't one the schema lists (enum or const)."""
    sch = schema(name, group)
    out = []
    for key, node in (sch.get("properties") or {}).items():
        if key not in fields:
            continue
        allowed = _allowed(node, sch, group)
        if allowed is not None and fields[key] not in allowed:
            out.append(f"{key}={fields[key]!r} (allowed: {', '.join(map(str, allowed))})")
    return out


def missing_fields(name: str, fields: dict, group: str = "records") -> list[str]:
    """Required fields of schema ``name`` that ``fields`` lacks (conditional rules included)."""
    sch = schema(name, group)
    seen, out = set(), []
    for f in _required(sch, sch, group, fields):
        if f.startswith("only one of") or f not in fields:
            if f not in seen:
                seen.add(f)
                out.append(f)
    return out


# --------------------------------------------------------------------------
# Record kinds
# --------------------------------------------------------------------------

def task_file_name(task_id: str) -> str:
    return task_id.replace("/", "__")


def incident_file_name(key: str) -> str:
    """An incident's file name: its key with ':' as '+' (a ':' can't be in a file name everywhere; the
    relay's key ids never hold '+')."""
    return key.replace(":", "+")


def _lead_of(root, role, factory) -> bool:
    a = find_agent(root, role)
    return bool(a and a.get("kind") == "lead" and a.get("factory") == factory)


# kind -> (schema, needs factory, has generated id, writer check)
KINDS = {
    "request": ("request", None, True),
    "change": ("change", None, True),
    "intake": ("intake", True, True),
    "run-record": ("run-record", True, True),
    "task": ("task", True, False),
    "checkpoint": ("checkpoint", None, False),
    "steward-report": ("steward-report", None, True),
    "incident": ("incident", True, False),  # written only through ns.py incident (nslib/incidents.py)
    "calendar-entry": ("calendar-entry", True, True),  # only through ns.py calendar (the files calendar adapter)
}


LEAD_NUMBERED = ("run-record", "task", "incident")


def check_lead_number(ctx, lead_number):
    """Refuse (exit 3) unless ``lead_number`` is the caller's current one in agents.json."""
    if lead_number is None:
        raise UsageError("give --lead-number")
    agent = find_agent(ctx.root, ctx.role)
    current = (agent or {}).get("lead_number")
    if current is None:
        raise Refused(f"{ctx.role} has no lead number in status/agents.json")
    if int(current) != int(lead_number):
        raise Refused(f"stale lead number {lead_number} for {ctx.role}: the current one is {current}")


def _writer_ok(kind, ctx, factory) -> str | None:
    """None if ctx.role may write this kind, else the reason."""
    root, role = ctx.root, ctx.role
    rk = role_kind(root, role)
    if kind == "change" and rk != "orchestrator":
        return "only the orchestrator writes changes"
    if kind == "intake" and rk not in ("orchestrator", "steward"):
        return "only the orchestrator (or the steward, for proposals) files intake items"
    if kind in ("run-record", "task", "incident") and not _lead_of(root, role, factory):
        return f"only the lead of factory {factory!r} (in status/agents.json) writes this"
    if kind == "calendar-entry" and not _lead_of(root, role, factory):  # ns.py calendar checks its area too
        return f"only a lead of factory {factory!r} (in status/agents.json) writes its calendars"
    if kind == "steward-report" and rk != "steward":
        return "only the steward writes steward reports"
    if kind == "checkpoint" and rk not in LONG_RUNNING:
        return "only long-running roles (lead, steward, orchestrator) keep a checkpoint"
    return None


def record_path(kind, fields, ctx, factory) -> Path:
    root = Path(ctx.root)
    rid = fields.get("id")
    if kind == "request":
        return root / "requests" / f"{rid}.md"
    if kind == "change":
        base = root / "factories" / factory if factory else root
        return base / "changes" / f"{rid}.md"
    if kind == "intake":
        return root / "factories" / factory / "intake" / f"{rid}.md"
    if kind == "run-record":
        return root / "factories" / factory / "runs" / ctx.now.strftime("%Y-%m") / f"{rid}.md"
    if kind == "task":
        return root / "factories" / factory / "tasks" / f"{task_file_name(rid)}.md"
    if kind == "incident":
        return root / "factories" / factory / "incidents" / f"{incident_file_name(rid)}.md"
    if kind == "calendar-entry":
        from . import calendar
        return (root / "factories" / factory / "calendars" / calendar.folder(fields["calendar"])
                / str(fields["start"])[:7] / f"{rid}.md")
    if kind == "checkpoint":
        return root / "agents" / ctx.role / "state.md"
    if kind == "steward-report":
        # The day's first report is <date>.md; later runs that day are <date>-2.md, -3.md, ...
        day = ctx.now.astimezone(timezone.utc).date().isoformat()
        n = 1
        while True:
            p = root / "steward" / (f"{day}.md" if n == 1 else f"{day}-{n}.md")
            if not p.exists():
                return p
            n += 1
    raise UsageError(f"unknown record kind {kind!r}")


def _norm_kind(kind: str) -> str:
    if kind not in KINDS:
        raise UsageError(f"unknown record kind {kind!r}; kinds: {', '.join(KINDS)}")
    return kind


def stamp(fields: dict, ctx, rid=None) -> dict:
    """Put the fields every record has first: skill, written_at, id, role, run."""
    out = {"skill": skill_version(), "written_at": now_iso(ctx)}
    if rid is not None:
        out["id"] = rid
    out["role"] = ctx.role
    if ctx.run:
        out["run"] = ctx.run
    for k, v in fields.items():
        if k not in out and k not in ("skill", "written_at", "role", "run"):
            out[k] = v
    return out


def write_record(ctx, kind, fields, body="", factory=None, lead_number=None) -> dict:
    """Write a new record of ``kind``. Returns {id, path, hash}."""
    kind = _norm_kind(kind)
    need_role(ctx)
    sch_name, needs_factory, gen_id = KINDS[kind]
    factory = factory or fields.get("factory")
    if needs_factory and not factory:
        raise UsageError(f"{kind} needs --factory")
    if factory is not None:
        check_name(factory, "factory")
        fields = {**fields, "factory": factory}
    reason = _writer_ok(kind, ctx, factory)
    if reason:
        raise Refused(f"{ctx.role}: {reason}")
    if kind in LEAD_NUMBERED:
        check_lead_number(ctx, lead_number)

    if kind == "checkpoint":
        return _write_checkpoint(ctx, fields, body, lead_number)

    if gen_id:
        rid = ids.new_id(ctx.role, now=ctx.now)
    else:
        rid = fields.get("id")
        if not rid:
            raise UsageError(f"{kind} needs its id in the fields")
    if kind == "task":
        check_name(rid, "task id", TASK_ID_RE)
    data = stamp(fields, ctx, rid)
    _check_fields(kind, sch_name, data)

    for _ in range(ids.NEW_ID_TRIES):
        path = record_path(kind, data, ctx, factory)
        text = join_front_matter(data, body)
        try:
            ids.write_new(path, text)
            break
        except FileExistsError:
            if not gen_id:
                raise Refused(f"refusing to overwrite {rel(ctx, path)}") from None
            if kind != "steward-report":  # a report takes the next free -N name instead
                data["id"] = ids.new_id(ctx.role, now=ctx.now)
    else:
        raise Refused(f"no free id for {ctx.role}")
    result = {"id": data["id"], "path": rel(ctx, path), "hash": hashing.digest(text)}
    if kind == "steward-report":
        latest = Path(ctx.root) / "steward" / "latest.json"
        tmp = latest.with_name(f".latest.{_secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, latest)
    return result


def _check_fields(kind, sch_name, data):
    missing = missing_fields(sch_name, data)
    invalid = bad_values(sch_name, data)
    if missing or invalid:
        parts = ([f"misses required fields: {', '.join(missing)}"] if missing else []) + (
            [f"has values the schema doesn't allow: {'; '.join(invalid)}"] if invalid else [])
        err = CheckFailed(f"{kind} " + " and ".join(parts))
        err.result = {"missing": missing, "invalid": invalid}
        raise err


def _write_checkpoint(ctx, fields, body, lead_number) -> dict:
    check_lead_number(ctx, lead_number)
    data = stamp({**fields, "lead_number": int(lead_number)}, ctx)
    _check_fields("checkpoint", "checkpoint", data)
    text = join_front_matter(data, body)
    size = len(text.encode("utf-8"))
    if size >= CHECKPOINT_MAX:
        err = CheckFailed(f"checkpoint is {size} bytes; it must stay under {CHECKPOINT_MAX}")
        err.result = {"bytes": size}
        raise err
    path = record_path("checkpoint", data, ctx, None)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".state.md.{_secrets.token_hex(4)}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return {"id": None, "path": rel(ctx, path), "hash": hashing.digest(text)}


# Path patterns (relative to the root) -> record kind, for check and show.
_PATTERNS = [
    (re.compile(r"^requests/(?P<id>[^/]+)\.md$"), "request"),
    (re.compile(r"^(factories/[^/]+/)?changes/(?P<id>[^/]+)\.md$"), "change"),
    (re.compile(r"^factories/[^/]+/intake/(?P<id>[^/]+)\.md$"), "intake"),
    (re.compile(r"^factories/[^/]+/runs/\d{4}-\d{2}/(?P<id>[^/]+)\.md$"), "run-record"),
    (re.compile(r"^factories/[^/]+/tasks/(?P<id>[^/]+)\.md$"), "task"),
    (re.compile(r"^factories/[^/]+/incidents/(?P<id>[^/]+)\.md$"), "incident"),
    (re.compile(r"^factories/[^/]+/calendars/[^/]+/\d{4}-\d{2}/(?P<id>[^/]+)\.md$"), "calendar-entry"),
    (re.compile(r"^agents/(?P<role>[^/]+)/state\.md$"), "checkpoint"),
    (re.compile(r"^steward/\d{4}-\d{2}-\d{2}(-[2-9]|-[1-9]\d+)?\.md$"), "steward-report"),
    (re.compile(r"^ledger/\d{4}-\d{2}/(?P<id>[^/]+)\.md$"), "ledger-event"),
]


def kind_of(relpath: str):
    for pat, kind in _PATTERNS:
        m = pat.match(relpath)
        if m:
            return kind, m
    return None, None


def check_record(ctx, path) -> list[dict]:
    """Findings for one record file: required fields, id format, id matches the file name."""
    p = Path(path)
    if not p.is_absolute():
        p = (Path(ctx.root) / p) if (Path(ctx.root) / p).exists() else p.resolve()
    try:
        relpath = rel(ctx, p)
    except ValueError:
        relpath = str(path)
    findings = []

    def add(field, problem):
        findings.append({"path": relpath, "field": field, "problem": problem})

    if not p.is_file():
        add(None, "no such file")
        return findings
    kind, m = kind_of(relpath)
    if kind is None:
        add(None, "not a record path nightshift knows")
        return findings
    try:
        fields, _ = read(p)
    except BadRecord as exc:
        add(None, f"unreadable: {exc}")
        return findings
    sch = "ledger-event" if kind == "ledger-event" else KINDS[kind][0]
    for f in missing_fields(sch, fields):
        add(f, "missing")
    for v in bad_values(sch, fields):
        add(v.split("=", 1)[0], f"value not allowed: {v}")
    if "role" in fields and fields["role"] is not None and not ids.ROLE_RE.match(str(fields["role"])):
        add("role", "not a role name")
    if kind == "checkpoint":
        if fields.get("role") and fields["role"] != m["role"]:
            add("role", f"checkpoint of {m['role']} written by {fields['role']}")
        size = p.stat().st_size
        if size >= CHECKPOINT_MAX:
            add(None, f"checkpoint is {size} bytes, over {CHECKPOINT_MAX}")
    elif kind == "task":
        if fields.get("id") and task_file_name(str(fields["id"])) != m["id"]:
            add("id", "id does not match the file name")
    elif kind == "incident":
        if fields.get("id") and incident_file_name(str(fields["id"])) != m["id"]:
            add("id", "id does not match the file name")
    elif "id" in (m.groupdict() if m else {}):
        rid = fields.get("id")
        if rid is not None and not ids.is_id(str(rid)):
            add("id", "not a nightshift id")
        elif rid is not None and rid != m["id"]:
            add("id", "id does not match the file name")
    elif kind == "steward-report":
        rid = fields.get("id")
        if rid is not None and not ids.is_id(str(rid)):
            add("id", "not a nightshift id")
    return findings


def find_by_id(root, rid: str):
    """Path of the record with this id (or task id), or None.

    Walks every .md file under the root. Fine for the core; if the
    project-files mount makes it slow, narrow it by the id's role and month.
    """
    root = Path(root)
    names = {f"{rid}.md", f"{task_file_name(rid)}.md"}
    for p in sorted(root.rglob("*.md")):
        if p.name in names and not p.name.startswith("."):
            return p
    return None


# Lists in a run record only grow; result and result_note are set once.
RUN_LISTS = ("timeline", "decisions", "ledger_events", "lessons", "other_model_calls",
             "probe_answers", "goal_readings", "reverted")
RUN_ONCE = ("result", "result_note")


def _check_reverted(ctx, data: dict, items: list) -> None:
    """Each ``reverted`` entry is {run, by}: ``run`` an earlier run record of this lead (same role and
    factory), ``by`` a done or done-by-owner event of a rollback_previous in the ledger. The earlier
    run's file is never touched: the mark lives in the lead's current run (plan host v1, T4)."""
    from . import ledger
    events = None
    for item in items:
        if not isinstance(item, dict) or set(item) != {"run", "by"}:
            raise UsageError("a reverted entry is {run: <earlier run id>, by: <the rollback's done event id>}")
        run, by = str(item["run"]), str(item["by"])
        check_id(run, "run id")
        if run == data.get("id"):
            raise UsageError("a reverted entry names an earlier run, not this one")
        path = find_by_id(ctx.root, run)
        if path is None or kind_of(rel(ctx, path))[0] != "run-record":
            raise NotFound(f"no run record with id {run}")
        earlier, _ = read(path)
        if earlier.get("role") != ctx.role or earlier.get("factory") != data.get("factory"):
            raise Refused(f"run {run} is {earlier.get('role')}'s of factory {earlier.get('factory')!r}: "
                          "a lead marks only its own runs reverted")
        if events is None:
            events = {e.get("id"): e for e in ledger.events(ctx.root)}
        ev = events.get(by)
        if ev is None or ev.get("kind") not in ("done", "done-by-owner") or ev.get("effect_type") != "rollback_previous":
            raise Refused(f"{by} is not a rollback's done event in the ledger")


def reverted_marks(root, run_id: str) -> list[dict]:
    """Every reverted mark that names run ``run_id``: {run, by, in} with ``in`` the run record holding it."""
    out = []
    for p in sorted(Path(root).glob("factories/*/runs/**/*.md")):
        try:
            data, _ = read(p)
        except Exception:  # an unreadable record holds no mark that can be trusted; record check names it
            continue
        for m in data.get("reverted") or []:
            if isinstance(m, dict) and str(m.get("run")) == run_id:
                out.append({"run": run_id, "by": m.get("by"), "in": data.get("id")})
    return out


def append_run(ctx, run_id, fields, lead_number=None) -> dict:
    """Add entries to an open run record. Never edits or removes an old entry."""
    need_role(ctx)
    check_id(run_id, "run id")
    path = find_by_id(ctx.root, run_id)
    if path is None or kind_of(rel(ctx, path))[0] != "run-record":
        raise NotFound(f"no run record with id {run_id}")
    data, body = read(path)
    if not _lead_of(ctx.root, ctx.role, data.get("factory")):
        raise Refused(f"{ctx.role}: only the lead of factory {data.get('factory')!r} appends to its runs")
    check_lead_number(ctx, lead_number)
    if data.get("result") is not None:
        raise Refused(f"run {run_id} is closed ({data['result']})")
    added = {}
    for key, value in fields.items():
        if key in RUN_ONCE and key == "result":
            invalid = bad_values("run-record", {"result": value})
            if invalid:
                raise UsageError(f"result: {invalid[0]}")
        if key in RUN_LISTS:
            items = value if isinstance(value, list) else [value]
            if key == "reverted":
                _check_reverted(ctx, data, items)
            data[key] = list(data.get(key) or []) + items
            added[key] = len(items)
        elif key in RUN_ONCE:
            if data.get(key) is not None:
                raise Refused(f"{key} is already set")
            data[key] = value
            added[key] = 1
        else:
            raise UsageError(f"{key}: a run record takes only entries for {', '.join(RUN_LISTS + RUN_ONCE)}")
    if not added:
        raise UsageError("nothing to append: give --set or --from")
    text = join_front_matter(data, body)
    tmp = path.with_name(f".{path.name}.{_secrets.token_hex(4)}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return {"id": run_id, "path": rel(ctx, path), "added": added, "hash": hashing.digest(text)}


# --------------------------------------------------------------------------
# CLI: record write | append | check | check-brief | show
# --------------------------------------------------------------------------

def _parser(prog):
    return argparse.ArgumentParser(prog=prog, add_help=False, exit_on_error=False)


def _parse(p, argv):
    try:
        args, extra = p.parse_known_args(argv)
    except (argparse.ArgumentError, SystemExit) as exc:
        raise UsageError(str(exc)) from None
    if extra:
        raise UsageError(f"unknown arguments: {' '.join(extra)}")
    return args


def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("record needs a subcommand: write, append, check, check-brief, show")
    sub, rest = argv[0], argv[1:]
    if sub == "write":
        p = _parser("record write")
        p.add_argument("kind")
        p.add_argument("--factory")
        p.add_argument("--from", dest="from_path")
        p.add_argument("--set", action="append", default=[])
        p.add_argument("--lead-number", type=int)
        a = _parse(p, rest)
        need_role(ctx)
        if a.kind == "incident":
            raise Refused("an incident is written with ns.py incident open, add and close, never record write")
        if a.kind == "calendar-entry":
            raise Refused("a calendar entry is written with ns.py calendar, which checks its scope and its one "
                          "writer, never record write")
        fields, body = load_input(a.from_path, a.set)
        return write_record(ctx, a.kind, fields, body, factory=a.factory, lead_number=a.lead_number)
    if sub == "append":
        p = _parser("record append")
        p.add_argument("kind")
        p.add_argument("id")
        p.add_argument("--from", dest="from_path")
        p.add_argument("--set", action="append", default=[])
        p.add_argument("--lead-number", type=int)
        a = _parse(p, rest)
        if _norm_kind(a.kind) != "run-record":
            raise UsageError("only a run record is appended to")
        fields, _ = load_input(a.from_path, a.set)
        return append_run(ctx, a.id, fields, a.lead_number)
    if sub == "check":
        if not rest:
            raise UsageError("record check needs one or more paths")
        findings = []
        for path in rest:
            findings += check_record(ctx, path)
        if findings:
            err = CheckFailed(f"{len(findings)} finding(s)")
            err.result = {"findings": findings}
            raise err
        return {"findings": []}
    if sub == "check-brief":
        p = _parser("record check-brief")
        p.add_argument("--from", dest="from_path", required=True)
        p.add_argument("--set", action="append", default=[])
        a = _parse(p, rest)
        fields, _ = load_input(a.from_path, a.set)
        # The fields the template says ns.py stamps are stamped here too, as record write does,
        # so a brief filled from its template passes; the result carries them for the brief.
        stamps = {"skill": skill_version(), "written_at": now_iso(ctx), "role": ctx.role}
        fields = {**fields, **{k: v for k, v in stamps.items() if fields.get(k) in (None, "") and v}}
        findings = [{"path": a.from_path, "field": f, "problem": "missing"} for f in missing_fields("brief", fields)]
        if findings:
            err = CheckFailed(f"{len(findings)} finding(s)")
            err.result = {"findings": findings}
            raise err
        return {"findings": [], "stamped": {k: fields[k] for k in stamps if k in fields}}
    if sub == "show":
        if len(rest) != 1:
            raise UsageError("record show needs one id")
        path = find_by_id(ctx.root, rest[0])
        if path is None:
            raise NotFound(f"no record with id {rest[0]}")
        kind, _ = kind_of(rel(ctx, path))
        fields, _ = read(path)
        return {"path": rel(ctx, path), "kind": kind, "fields": fields}
    raise UsageError(f"unknown subcommand: record {sub}")
