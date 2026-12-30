"""The owner's setup to-dos, built from what is actually used, never from a fixed list.

Spec, "Setting up and changing a factory": project steps come with
/factory init; each factory's steps come with /factory new, only for the
services and triggers its type uses. Where each step comes from:

- the core itself: two project steps every project needs (the project
  instructions lines; and, per factory with targets, its network allowlist
  entries), plus "choose an adapter" for a service role a factory uses that
  nightshift.yaml hasn't chosen yet;
- each used service role's adapter: its manifest's ``setup`` steps;
- the type: its ``setup`` steps keyed ``service:<role>``, ``trigger:<kind>`` or ``tool:<name>``,
  raised only when that service is used, that trigger is switched on, or that tool is in tools.

A service role is used when the type requires it, or a ``tools`` entry of
the factory names it. Every to-do has a ``topic`` (``setup:<scope>:<id>``,
where an adapter's steps are project-wide, so two factories using the same
service share them). The orchestrator raises each as a ``todo`` request with
that topic; a to-do is done once the request has an ``answer`` event (the
orchestrator writes it after it confirms the done check).

A to-do may also carry a ``check`` a script can run, one of CHECK_KINDS:
``path_exists`` (a path under nightshift/ exists) or ``config_set`` (a key
of nightshift.yaml, or ``<file>:<key>`` for another YAML file under
nightshift/, has a value). ``setup todos`` runs it and reports
``check_passed`` with ``check_output``; it never answers or withdraws
anything itself. When the check passes the orchestrator withdraws the to-do
(a ``withdrawn`` event, the check output as its reason), so no answer is
written for the owner; a to-do withdrawn while its check passes counts as
done. A to-do without a check is the owner's alone.
"""

from __future__ import annotations

from pathlib import Path

from . import NotEnabled, NotFound, UsageError, adapters, ledger, records
from . import effective as eff

CORE_PROJECT = [
    {"id": "instructions",
     "text": "Add two lines to the project instructions: the orchestrator reads nightshift/nightshift.yaml "
             "first on every wake, and its checkpoint is nightshift/agents/orchestrator/state.md.",
     "done_check": "The orchestrator sees both lines in its project instructions on its next wake."},
]

CHECK_KINDS = ("path_exists", "config_set")


def _inside(root: Path, rel) -> Path:
    """The path under nightshift/, refused if it is absolute, climbs out, or resolves outside through a link."""
    bad = not isinstance(rel, str) or not rel or Path(rel).is_absolute() or ".." in Path(rel).parts
    if not bad:
        path = Path(root) / rel
        try:
            path.resolve().relative_to(Path(root).resolve())
        except ValueError:
            bad = True
    if bad:
        raise records.BadRecord(f"a setup check names a path outside nightshift/: {rel!r}")
    return path


def run_check(root: Path, check: dict) -> tuple[bool, str]:
    """(passed, output) for one machine check, {kind: argument}."""
    if not isinstance(check, dict) or len(check) != 1 or next(iter(check)) not in CHECK_KINDS:
        raise records.BadRecord(f"a setup check is one of {', '.join(CHECK_KINDS)}: {check!r}")
    kind, arg = next(iter(check.items()))
    if kind == "path_exists":
        found = _inside(root, arg).exists()
        return found, f"{arg} {'exists' if found else 'is missing'}"
    rel, _, key = arg.rpartition(":") if isinstance(arg, str) else ("", "", "")
    rel = rel or "nightshift.yaml"
    if not key:
        raise records.BadRecord(f"config_set names no key: {arg!r}")
    value = eff.read_yaml_if(_inside(root, rel))
    for part in key.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    # The output names the key, never its value: it may end up as a ledger reason.
    if value in (None, "", [], {}):
        return False, f"{rel} {key} is not set"
    return True, f"{rel} {key} is set"


def _adapter_name(ns: dict, rules: dict, role: str):
    for tool in (rules.get("tools") or {}).values():
        if isinstance(tool, dict) and tool.get("role") == role and tool.get("adapter"):
            return tool["adapter"]
    value = (ns.get("services") or {}).get(role)
    return value.get("adapter") if isinstance(value, dict) else value


def used_services(type_def: dict, rules: dict) -> list[str]:
    services = type_def.get("services") or {}
    used = list(services.get("required") or [])
    for tool in (rules.get("tools") or {}).values():
        if isinstance(tool, dict) and tool.get("role") and tool["role"] not in used:
            used.append(tool["role"])
    return used


def _steps(root: Path, factory: str | None, raised=()) -> list[dict]:
    """The to-dos in force; ``raised`` (topics already raised) keeps a core to-do listed after its
    check starts to pass, so the orchestrator can see it pass and withdraw it."""
    ns = eff.read_yaml(root / "nightshift.yaml") or {}
    out = []

    def add(scope, step, source, result=None):
        out.append({"step": step["id"], "scope": scope, "topic": f"setup:{scope}:{step['id']}",
                    "text": step["text"], "done_check": step["done_check"], "from": source,
                    **({"check": step["check"]} if step.get("check") else {}),
                    **({"_result": result} if result else {})})

    if factory is None:
        for step in CORE_PROJECT:
            add("project", step, "core")
        return out
    parts = eff.factory_parts(root, factory)
    rules = eff.effective(root, factory)[0]
    setup = parts["type"].get("setup") or {}
    for role in used_services(parts["type"], rules):
        name = _adapter_name(ns, rules, role)
        choose = f"choose-{role.replace('_', '-')}"
        if not name or f"setup:{factory}:{choose}" in raised:
            add(factory, {"id": choose,
                          "text": f"Choose the adapter for the {role.replace('_', ' ')} in nightshift.yaml "
                                  "(a /factory change).",
                          "done_check": f"nightshift.yaml services.{role} names an adapter.",
                          "check": {"config_set": f"services.{role}"}}, "core",
                # an adapter named by a tools entry also passes: the same lookup that raised the to-do
                result=(True, f"an adapter is chosen for the {role.replace('_', ' ')}") if name else None)
        if name:
            try:
                man = adapters.manifest(adapters.find(role, name))
            except (NotFound, NotEnabled):
                add(factory, {"id": f"adapter-{name}",
                              "text": f"The {role.replace('_', ' ')} adapter {name} isn't in this skill version.",
                              "done_check": f"adapters/{role}/{name}/adapter.yaml exists."}, "core")
                man = {}
            for step in man.get("setup") or []:
                add(f"{role}-{name}".replace("_", "-"), step, f"adapter {name}")
        for step in setup.get(f"service:{role}") or []:
            add(factory, step, f"type, service:{role}")
    kinds = []
    for t in rules.get("triggers") or []:
        if isinstance(t, dict) and t.get("enabled", True) is not False and t.get("kind") not in kinds:
            kinds.append(t.get("kind"))
    for kind in kinds:
        for step in setup.get(f"trigger:{kind}") or []:
            add(factory, step, f"type, trigger:{kind}")
    for tool in rules.get("tools") or {}:
        for step in setup.get(f"tool:{tool}") or []:
            add(factory, step, f"type, tool:{tool}")
    urls = [t.get("url") or t.get("name") for t in rules.get("targets") or [] if isinstance(t, dict)]
    if urls:
        add(factory, {"id": "allowlist",
                      "text": "Add these addresses to the environment's network allowlist: " + ", ".join(urls) + ".",
                      "done_check": "A check of each address from a factory thread gets an answer."}, "core")
    seen, unique = set(), []
    for t in out:
        if t["topic"] not in seen:
            seen.add(t["topic"])
            unique.append(t)
    return unique


def _requests_by_topic(root: Path) -> dict[str, str]:
    out = {}
    for p in sorted((root / "requests").glob("*.md")):
        try:
            fields, _ = records.read(p)
        except Exception:  # noqa: BLE001 - a bad request is the steward's finding, not ours
            continue
        if fields.get("kind") == "todo" and str(fields.get("topic") or "").startswith("setup:"):
            out[fields["topic"]] = fields.get("id") or p.stem
    return out


def todos(ctx, factory: str | None = None) -> dict:
    """Result: todos [{step, scope, topic, text, done_check, from, request, done}, plus check,
    check_passed and check_output for a to-do with a machine check], incomplete."""
    root = Path(ctx.root)
    if factory is not None:
        records.check_name(factory, "factory", records.FACTORY_RE)
    asked = _requests_by_topic(root)
    steps = _steps(root, factory, raised=set(asked))
    answered = {e.get("request") for e in ledger.events(root, kind="answer")}
    withdrawn = {e.get("request") for e in ledger.events(root, kind="withdrawn")}
    for t in steps:
        t["request"] = asked.get(t["topic"])
        if "check" in t:
            passed, output = run_check(root, t["check"])
            if not passed and t.get("_result"):
                passed, output = t["_result"]  # the adapter was found where the to-do's lookup looks
            t["check_passed"], t["check_output"] = passed, output
        t.pop("_result", None)
        t["done"] = bool(t["request"] and (t["request"] in answered or (
            t.get("check_passed") and t["request"] in withdrawn)))
    return {"todos": steps, "incomplete": sum(1 for t in steps if not t["done"])}


def cli(argv: list[str], ctx) -> dict:
    argv = list(argv)
    if argv[:1] != ["todos"]:
        raise UsageError("usage: setup todos [--factory NAME]")
    argv = argv[1:]
    factory = eff.take(argv, "--factory")
    eff.no_more(argv)
    return todos(ctx, factory)
