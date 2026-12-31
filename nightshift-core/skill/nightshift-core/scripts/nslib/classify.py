"""Is a change a tightening (applies at once) or a loosening (waits for the owner)?

Spec, "Setting up and changing a factory": tightening applies at once and
is logged: lower limits, fewer auto actions or tools, an extra check, a
pause. Everything else needs the owner, including changes that look
harmless. Anything not on the list needs approval.

The field-level part of that fixed list is written on each schema field
as ``x-merge`` (docs/config.md, Merge rules), so this module holds no
field names. It compares the effective rules before and after the change:

| x-merge  | tighter                      | looser                     |
|----------|------------------------------|----------------------------|
| down     | a lower number or duration   | a higher one, or no limit  |
| order    | a later value in x-order     | an earlier value           |
| shrink   | entries removed              | entries added              |
| grow     | entries added                | entries removed            |
| merge    | decided per key, by x-keys   |                            |
| replace  | (never)                      | any change                 |

Changes that are not a field diff are decided here, by this list:
an end whose ends_when is met (tighter; any other end, and every remove, is looser);
a pause, or a trigger switched off (tighter, unless the schema marks it
a safety check with x-safety, as it does an alert trigger); an edit to principles.md, a rule or a context doc, or
to a type's role files or principle pack (looser); a new factory or a new
effect type (looser); an effect entry's checks (by its own x-merge, so an
extra check is tighter); anything else in an effect entry, such as a new
executor or undo (looser). A file the list doesn't name is a loosening, and
a change that mixes directions is a loosening.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import UsageError
from . import effective as eff

TIGHTER = {
    "down": "lower limits",
    "order": "a stricter setting: lower limits or fewer auto actions",
    "shrink": "fewer auto actions or tools",
    "grow": "an extra check",
    "keys-shrink": "fewer auto actions or tools",
}
LOOSER = {
    "down": "a higher cap",
    "order": "a looser setting, such as a write moved to auto",
    "shrink": "a new tool, target, scope or other entry",
    "grow": "a check or guardrail removed",
    "replace": "unlisted: a changed field",
    "keys-shrink": "a new tool, target, scope or other entry",
    "keys-fixed": "a role added or removed",
    "no-rule": "unlisted: a changed field",
}

_PAUSE = re.compile(r"^/factory\s+(?:[a-z][a-z0-9_-]*\s+)?pause\s*$")
_EFFECT_ACTOR_FIELDS = {"executor", "undo", "through", "search"}

_DURATION = re.compile(r"^([0-9]+)(m|h|d)$")


def _num(v):
    """A comparable number for x-merge down: integers as they are, durations in minutes."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        m = _DURATION.match(v)
        if m:
            return int(m.group(1)) * {"m": 1, "h": 60, "d": 1440}[m.group(2)]
    return None


def _covered(after: list, before: list) -> bool:
    """Every entry of ``after`` is in ``before``; a path pattern may also narrow one ("**" to "src/**")."""
    from .validate import glob_within

    keys = {_key(x) for x in before}
    return all(_key(x) in keys or (isinstance(x, str) and any(
        isinstance(y, str) and glob_within(x, y) for y in before)) for x in after)


def _key(v) -> str:
    return json.dumps(v, sort_keys=True)


class Diff:
    def __init__(self):
        self.reasons: list[dict] = []

    def add(self, path: str, direction: str, label: str):
        self.reasons.append({"path": path, "direction": direction, "rule": label})

    def tighter(self, path, rule):
        self.add(path, "tighten", TIGHTER[rule])

    def looser(self, path, rule_or_label):
        self.add(path, "loosen", LOOSER.get(rule_or_label, rule_or_label))


def compare(before, after, node, base, path: str, d: Diff, as_object: bool = False):
    """Record how ``after`` differs from ``before`` under schema ``node``."""
    if json.dumps(before, sort_keys=True) == json.dumps(after, sort_keys=True):
        return
    rule = (node or {}).get("x-merge")
    if as_object or rule == "merge":
        if (before is None or isinstance(before, dict)) and (after is None or isinstance(after, dict)):
            _compare_object(before or {}, after or {}, node or {}, base, path, d)
            return
    if rule == "down":
        default = (node or {}).get("default")
        b = _num(before if before is not None else default)
        a = _num(after if after is not None else default)
        if a is None and b is None:
            d.looser(path, "replace")
        elif a is None:
            d.looser(path, "down")  # the limit is gone
        elif b is None or a < b:
            d.tighter(path, "down")
        else:
            d.looser(path, "down")
        return
    if rule == "order":
        order = [_key(x) for x in node.get("x-order", [])]
        missing = node.get("x-missing")
        b = before if before is not None else missing
        a = after if after is not None else missing
        if _key(a) in order and _key(b) in order:
            if order.index(_key(a)) > order.index(_key(b)):
                d.tighter(path, "order")
            elif order.index(_key(a)) < order.index(_key(b)):
                d.looser(path, "order")
            return
        d.looser(path, "order")
        return
    if rule in ("shrink", "grow"):
        b = {_key(x) for x in (before or [])} if isinstance(before or [], list) else None
        a = {_key(x) for x in (after or [])} if isinstance(after or [], list) else None
        if a is None or b is None:
            d.looser(path, "replace")
        elif rule == "shrink":
            (d.tighter if _covered(after or [], before or []) else d.looser)(path, "shrink")
        else:
            (d.tighter if a >= b else d.looser)(path, "grow")
        return
    if _switched_off(before, after, node, base):
        d.add(path, "tighten", "a trigger or other entry switched off")
        return
    d.looser(path, "replace" if rule == "replace" else "no-rule")


def _is_safety(entry: dict, items: dict) -> bool:
    """Is this entry a safety check? The items schema says which by field value (x-safety)."""
    marks = items.get("x-safety") or {}
    return any(entry.get(field) in values for field, values in marks.items())


def _switched_off(before, after, node, base) -> bool:
    """True if ``after`` is ``before`` with one or more entries newly ``enabled: false`` and nothing else.

    Only for lists whose items have an ``enabled`` field in the schema (triggers today).
    """
    if not isinstance(before, list) or not isinstance(after, list) or len(before) != len(after):
        return False
    items = (node or {}).get("items")
    items = eff.annotated(items, base)[0] if isinstance(items, dict) else {}
    if "enabled" not in (items.get("properties") or {}):
        return False
    changed = False
    for b, a in zip(before, after):
        if _key(b) == _key(a):
            continue
        if not isinstance(b, dict) or not isinstance(a, dict):
            return False
        rest_b = {k: v for k, v in b.items() if k != "enabled"}
        rest_a = {k: v for k, v in a.items() if k != "enabled"}
        if _key(rest_b) != _key(rest_a) or b.get("enabled", True) is False or a.get("enabled") is not False:
            return False
        if _is_safety(a, items):  # switching a safety check off loosens
            return False
        changed = True
    return changed


def _compare_object(before: dict, after: dict, node: dict, base: str, path: str, d: Diff):
    props = node.get("properties", {})
    keys_rule = node.get("x-keys")
    for k in sorted(set(before) | set(after), key=str):
        sub, sbase = eff.child(node, base, k)
        where = f"{path}.{k}" if path else str(k)
        if k in before and k in after:
            compare(before[k], after[k], sub, sbase, where, d)
        elif k in props or keys_rule is None:
            compare(before.get(k), after.get(k), sub, sbase, where, d)
        elif keys_rule == "order":
            compare(before.get(k), after.get(k), sub, sbase, where, d)
        elif keys_rule == "shrink":
            (d.tighter if k in before else d.looser)(where, "keys-shrink")
        else:
            d.looser(where, "keys-fixed")


def compare_effects(before: dict, after: dict, d: Diff):
    """The effective registry: an extra check tightens; a new effect or executor loosens."""
    node, base = eff.root_node("effect")
    for name in sorted(set(before) | set(after)):
        where = f"effects.{name}"
        if name not in before:
            d.looser(where, "a new effect type")
        elif name not in after:
            d.looser(where, "unlisted: an effect type removed")
        else:
            sub = Diff()
            compare(before[name], after[name], node, base, where, sub, as_object=True)
            for r in sub.reasons:
                field = r["path"].split(".")[2] if r["path"].count(".") >= 2 else ""
                if r["direction"] == "loosen" and field in _EFFECT_ACTOR_FIELDS:
                    r = dict(r, rule="a new executor or undo for an effect")
                d.reasons.append(r)


def compare_definitions(before: dict | None, after: dict | None, d: Diff, prefix: str):
    if before is None:
        d.looser(prefix, "a new factory")
        return
    if after is None:
        d.looser(prefix, "unlisted: a factory removed")
        return
    node, base = eff.root_node("factory-type")
    b = {k: v for k, v in before.items() if k != "effects"}
    a = {k: v for k, v in after.items() if k != "effects"}
    compare(b, a, node, base, prefix, d, as_object=True)
    compare_effects(before.get("effects") or {}, after.get("effects") or {}, d)


def _factory_rules(root: Path, name: str):
    fdir = eff.factory_dir(root, name)
    if not (fdir / "factory.yaml").is_file() and not (fdir / "type" / "type.yaml").is_file():
        return None  # a new factory (its folder may hold only the change file)
    return eff.effective(root, name)[0]


def _compare_lock(root: Path, after_root: Path, name: str, changed: dict, d: Diff):
    """A lock follows its type/; any other difference in it is a loosening."""
    rel = f"factories/{name}/type.lock.yaml"
    before = eff.read_yaml_if(root / rel) or {}
    after = eff.read_yaml_if(after_root / rel) or {}
    if _key(before.get("excluded_principles") or []) != _key(after.get("excluded_principles") or []):
        d.looser(rel, "an edit to principles.md or a policy-kind doc (principles left out)")
        return
    type_changed = any(r.startswith(f"factories/{name}/type/") for r in changed)
    if not type_changed:
        d.looser(rel, "unlisted: type.lock.yaml changed without its type")


def _read(root: Path, rel: str):
    p = Path(root) / rel
    return p.read_text(encoding="utf-8") if p.is_file() else None


def classify(root, change_id: str) -> dict:
    """Result: class (tighten or loosen), class_rule, reasons [{path, direction, rule}]."""
    root = Path(root)
    fields, _, files, _ = eff.read_change(root, change_id)
    d = Diff()
    command = str(fields.get("command") or "").strip()
    # An end or a remove is decided by its block alone (docs/formats.md, "Ending a factory"):
    # the nightshift.yaml it carries only drops the ended factories.
    if fields.get("remove"):
        return {"class": "loosen", "class_rule": "remove: always the owner's approval", "reasons": []}
    if fields.get("end"):
        cond = fields["end"].get("condition_met") or {}
        rules = _factory_rules(root, fields["end"].get("factory")) or {}
        ends_when = rules.get("ends_when") if isinstance(rules.get("ends_when"), dict) else {}
        # Only the approved definition's own ends_when form counts, in a temporary factory.
        if cond.get("met") is True and rules.get("lifetime") == "temporary" and cond.get("ends_when") in ends_when:
            return {"class": "tighten", "class_rule": "an end whose ends_when is met (factory end-check)",
                    "reasons": [{"path": "end.condition_met", "direction": "tighten",
                                 "rule": "an end whose ends_when is met (factory end-check)"}]}
        return {"class": "loosen", "class_rule": "an end: the owner's approval", "reasons": []}
    if _PAUSE.match(command):
        d.add("command", "tighten", "a pause")
    changed = {rel: text for rel, text in files.items() if _read(root, rel) != text}
    factories: set[str] = set()
    with eff.overlay(root, change_id) as after_root:
        for rel in sorted(changed):
            parts = Path(rel).parts
            if rel == "nightshift.yaml":
                node, base = eff.root_node("nightshift")
                before = eff.read_yaml(root / rel) if (root / rel).is_file() else None
                compare(before or {}, eff.read_yaml(after_root / rel) or {}, node, base, "nightshift.yaml", d,
                        as_object=True)
            elif parts[0] == "factories" and len(parts) >= 3:
                name = parts[1]
                factories.add(name)
                if parts[2] == "factory.yaml" or _factory_rules(root, name) is None:
                    continue  # judged on the effective rules below; a new factory is judged whole
                if parts[2] == "type.lock.yaml":
                    _compare_lock(root, after_root, name, changed, d)
                    continue
                if parts[2] == "type" and parts[-1] == "type.yaml" and len(parts) == 4:
                    continue
                tdef = eff.read_yaml_if(after_root / "factories" / name / "type" / "type.yaml") or {}
                if parts[2] == "type" and "/".join(parts[3:]) == tdef.get("registry"):
                    continue  # judged through the effective registry below
                what = "the type's principle pack" if "/".join(parts[3:]) == tdef.get("principle_pack") else rel
                d.looser(rel, f"an edit to principles.md or a policy-kind doc ({what})"
                         if what != rel else f"unlisted: {rel}")
            elif parts[0] == "rules":
                d.looser(rel, "an approval rule: any change under rules/ is the owner's (approval-rules)")
            elif rel == "principles.md" or parts[0] in ("context",):
                d.looser(rel, "an edit to principles.md or a policy-kind doc")
            else:
                d.looser(rel, f"unlisted: {rel}")
        for name in sorted(factories):
            before = _factory_rules(root, name)
            after = _factory_rules(after_root, name)
            compare_definitions(before, after, d, f"factories/{name}")
    loosen = [r for r in d.reasons if r["direction"] == "loosen"]
    if loosen:
        return {"class": "loosen", "class_rule": loosen[0]["rule"], "reasons": d.reasons}
    if d.reasons:
        return {"class": "tighten", "class_rule": d.reasons[0]["rule"], "reasons": d.reasons}
    # Nothing on the list: only a pause (above) tightens without a field diff.
    return {"class": "loosen", "class_rule": "unlisted", "reasons": []}


def cli(argv: list[str], ctx) -> dict:
    """``config classify --change ID``."""
    argv = list(argv)
    if not argv or argv[0] != "classify":
        raise UsageError("usage: config classify --change ID")
    argv = argv[1:]
    change = eff.take(argv, "--change")
    eff.no_more(argv)
    if not change:
        raise UsageError("config classify needs --change")
    return classify(eff._ctx(ctx, "root", "nightshift"), change)
