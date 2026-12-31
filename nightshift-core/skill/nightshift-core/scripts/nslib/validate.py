"""The validator: every rule a config must pass before a change is applied.

Spec, "Setting up and changing a factory": the validator checks the
schema, that area paths don't overlap inside or across factories, that
every provides name a task depends on exists, that overlapping inputs have
a primary, that roles, principle ids and model names exist, that a tool
for another model is granted only to leads, that every auto effect has a
check and an undo, that schedules name a time zone and the steward runs
before the daily report, that the lock hash matches type/, that every
action name exists in the effect registry, and that no file holds a
secret. Also (docs/config.md): repo_settings cover the repos a factory's
code host works in, and tool options are the ones the tool's role declares.

Each rule is a function ``rule_<id>(project) -> findings``; ``RULES``
lists them in order. A finding is ``{rule, path, message}``, with
``path`` relative to ``nightshift/``. Rules read the effective
definition, never the yaml text, and key on role kinds, service roles
and schema annotations, never on a factory's or vendor's name.

The schema rule uses a small stdlib checker for the JSON Schema subset
that docs/config.md lists ("For validator authors"), plus ``allOf``,
``if`` and ``then`` so record schemas can be checked with it too.
"""

from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path
from urllib.parse import urldefrag, urljoin

from . import CheckFailed, NeedsOwner, NotFound, NsError, UsageError, ledger, records
from . import effective as eff
from .hashing import digest, digest_file, digest_tree
from .secrets import scan as scan_secrets

# --------------------------------------------------------------------------
# JSON Schema subset


def schema_errors(instance, name_or_id: str) -> list[str]:
    """Errors of ``instance`` against a schema named in effective.SCHEMA_IDS, or by $id."""
    sid = eff.SCHEMA_IDS.get(name_or_id, name_or_id)
    url, frag = urldefrag(sid)
    node, base = eff.resolve("#" + frag if frag else url, url)
    out: list[str] = []
    _check(instance, node, base, "", out)
    return out


def _type_ok(value, t) -> bool:
    if isinstance(t, list):
        return any(_type_ok(value, x) for x in t)
    return {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
        "null": value is None,
    }.get(t, False)


def _same(a, b) -> bool:
    """JSON equality: true is not 1."""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _check(v, s, base: str, at: str, out: list[str]):
    where = at or "(top)"
    if s is True or s == {}:
        return
    if s is False:
        out.append(f"{where}: not allowed")
        return
    if "$id" in s:
        base = urldefrag(urljoin(base, s["$id"]))[0]
    if "$ref" in s:
        target, tbase = eff.resolve(s["$ref"], base)
        _check(v, target, tbase, at, out)
    if "type" in s and not _type_ok(v, s["type"]):
        out.append(f"{where}: should be {s['type']}")
        return
    if "const" in s and not _same(v, s["const"]):
        out.append(f"{where}: should be {s['const']!r}")
    if "enum" in s and not any(_same(v, e) for e in s["enum"]):
        out.append(f"{where}: {v!r} is not one of {s['enum']}")
    if isinstance(v, str):
        if "pattern" in s and not re.search(s["pattern"], v):
            out.append(f"{where}: {v!r} doesn't match {s['pattern']}")
        if "minLength" in s and len(v) < s["minLength"]:
            out.append(f"{where}: too short")
        if "maxLength" in s and len(v) > s["maxLength"]:
            out.append(f"{where}: too long")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "minimum" in s and v < s["minimum"]:
            out.append(f"{where}: below {s['minimum']}")
        if "maximum" in s and v > s["maximum"]:
            out.append(f"{where}: above {s['maximum']}")
    if isinstance(v, list):
        if "minItems" in s and len(v) < s["minItems"]:
            out.append(f"{where}: fewer than {s['minItems']} items")
        if "maxItems" in s and len(v) > s["maxItems"]:
            out.append(f"{where}: more than {s['maxItems']} items")
        if s.get("uniqueItems") and len({json.dumps(x, sort_keys=True) for x in v}) < len(v):
            out.append(f"{where}: items repeat")
        if isinstance(s.get("items"), (dict, bool)):
            for k, item in enumerate(v):
                _check(item, s["items"], base, f"{at}[{k}]", out)
        if "contains" in s and not any(not _sub(x, s["contains"], base) for x in v):
            out.append(f"{where}: no item matches 'contains'")
    if isinstance(v, dict):
        if "minProperties" in s and len(v) < s["minProperties"]:
            out.append(f"{where}: fewer than {s['minProperties']} fields")
        if "maxProperties" in s and len(v) > s["maxProperties"]:
            out.append(f"{where}: more than {s['maxProperties']} fields")
        for key in s.get("required", []):
            if key not in v:
                out.append(f"{where}: missing {key!r}")
        props = s.get("properties", {})
        for key, value in v.items():
            path = f"{at}.{key}" if at else key
            if "propertyNames" in s:
                errs = _sub(key, s["propertyNames"], base)
                if errs:
                    out.append(f"{path}: bad name ({errs[0].split(': ', 1)[-1]})")
            if key in props:
                _check(value, props[key], base, path, out)
            elif "additionalProperties" in s:
                extra = s["additionalProperties"]
                if extra is False:
                    out.append(f"{path}: unknown field")
                elif isinstance(extra, dict):
                    _check(value, extra, base, path, out)
    for sub in s.get("allOf", []):
        _check(v, sub, base, at, out)
    if "anyOf" in s and not any(not _sub(v, x, base) for x in s["anyOf"]):
        out.append(f"{where}: matches none of the allowed forms")
    if "oneOf" in s:
        n = sum(1 for x in s["oneOf"] if not _sub(v, x, base))
        if n != 1:
            out.append(f"{where}: matches {n} of the allowed forms, needs exactly one")
    if "if" in s and not _sub(v, s["if"], base):
        if "then" in s:
            _check(v, s["then"], base, at, out)
    elif "if" in s and "else" in s:
        _check(v, s["else"], base, at, out)


def _sub(v, s, base) -> list[str]:
    out: list[str] = []
    _check(v, s, base, "", out)
    return out


# --------------------------------------------------------------------------
# The project, loaded once for all rules


class Project:
    """Everything the rules read, with read errors kept as findings."""

    def __init__(self, root, ending: dict | None = None):
        self.root = Path(root)
        self.findings: list[dict] = []
        self.notes: list[dict] = []  # told, never refused: a grant of a reserved relay route (rule_relay)
        # Factories an end or remove change being checked takes away: {name: its end block}. The change
        # drops them from nightshift.yaml, so they are still read here as they are now.
        self.ending = dict(ending or {})
        self.config = self._yaml("nightshift.yaml") or {}
        self.factories: dict[str, dict] = {}
        self.core_registry = eff.core_registry()
        names = list(self.config.get("factories") or []) + sorted(self.ending)
        on_disk = sorted(p.name for p in (self.root / "factories").glob("*") if p.is_dir())
        for name in on_disk:
            if name not in names:
                self.add("names", f"factories/{name}", "folder for a factory not listed in nightshift.yaml factories")
        for name in names:
            if not isinstance(name, str):
                continue
            try:
                parts = eff.factory_parts(self.root, name)
            except (NotFound, eff.YamlError) as e:
                self.add("schema", f"factories/{name}", str(e))
                continue
            parts["effective"] = eff.merge_definition(parts["type"], parts["factory"])
            parts["effects"] = eff.merge_registry(self.core_registry, parts["type_registry"],
                                                  eff.service_roles(parts["type"], parts["effective"]))
            self.factories[name] = parts

    def _yaml(self, rel):
        try:
            return eff.read_yaml(self.root / rel)
        except (NotFound, eff.YamlError) as e:
            self.add("schema", rel, str(e))
            return None

    def add(self, rule: str, path: str, message: str):
        self.findings.append({"rule": rule, "path": path, "message": message})


def _f(name: str, rel: str = "") -> str:
    return f"factories/{name}/{rel}" if rel else f"factories/{name}"


# --------------------------------------------------------------------------
# Rules


def _without_removals(fac: dict, type_def: dict, node: dict, base: str) -> dict:
    """factory.yaml without its nulls that leave out a key the type has (docs/config.md, "Merge rules"):
    the merge takes them out, so they aren't values to check. Any other null stays, and is a finding."""
    out = {}
    for key, value in fac.items():
        sub, sbase = eff.child(node, base, key)
        have = type_def.get(key)
        if (sub or {}).get("x-merge") == "merge" and isinstance(value, dict) and isinstance(have, dict):
            value = {k: v for k, v in value.items() if v is not None or k not in have}
            value = _without_removals(value, have, sub, sbase)
        out[key] = value
    return out


def rule_schema(p: Project):
    """Each file against its schema, and the effective definition as a complete type."""
    if p.config:
        for e in schema_errors(p.config, "nightshift"):
            p.add("schema", "nightshift.yaml", e)
    for name, f in p.factories.items():
        own = schema_errors(_without_removals(f["factory"], f["type"], *eff.root_node("factory-type")), "factory")
        for e in own:
            p.add("schema", _f(name, "factory.yaml"), e)
        if f["factory"].get("factory") != name:
            p.add("schema", _f(name, "factory.yaml"), f"factory: should be {name!r}, the folder's name")
        for e in schema_errors(f["type"], "factory-type"):
            p.add("schema", _f(name, "type/type.yaml"), e)
        for e in schema_errors(f["effective"], "factory-type"):
            if e not in own:  # reported once, against the file that caused it
                p.add("schema", _f(name, "(effective)"), e)
        if f["lock"] is None:
            p.add("schema", _f(name, "type.lock.yaml"), "missing")
        else:
            for e in schema_errors(f["lock"], "type-lock"):
                p.add("schema", _f(name, "type.lock.yaml"), e)
        if f["type_registry"]:
            reg = _f(name, "type/" + f["type"].get("registry", ""))
            for e in schema_errors(f["type_registry"], "type-registry"):
                p.add("schema", reg, e)


def rule_names(p: Project):
    """Places in scopes are repos or tools; areas, leads, tools and agents named in rules exist."""
    repos = set(p.config.get("repos") or [])
    for name, f in p.factories.items():
        d = f["effective"]
        tools = d.get("tools") or {}
        agents = d.get("agents") or {}
        areas = d.get("areas") or []
        area_names = [a.get("name") for a in areas]
        if len(set(area_names)) < len(area_names):
            p.add("roles", _f(name), "two areas share a name")
        scopes = [("scope", d.get("scope") or {})] + [(f"areas.{a.get('name')}.scope", a.get("scope") or {}) for a in areas]
        for where, scope in scopes:
            for place, pats in scope.items():
                for pat in pats or []:
                    if isinstance(pat, str) and bad_pattern(pat):
                        p.add("area-overlap", _f(name, where), f"{place}:{pat} is absolute or uses '..'")
                if place not in repos and place not in tools:
                    p.add("names", _f(name, where), f"place {place!r} is neither a repo in nightshift.yaml nor a tool")
        for agent, a in agents.items():
            for grant in a.get("tools") or []:
                tool, _, route = grant.partition(":")
                if tool not in tools:
                    p.add("roles", _f(name, f"agents.{agent}.tools"), f"tool {tool!r} isn't in tools")
                elif route and route not in (tools[tool].get("routes") or []):
                    p.add("roles", _f(name, f"agents.{agent}.tools"), f"route {route!r} isn't in {tool}'s routes")
        for k, item in enumerate((d.get("triggers") or []) + (d.get("intake") or [])):
            if item.get("area") and item["area"] not in area_names:
                p.add("roles", _f(name), f"{item.get('kind')}: area {item['area']!r} doesn't exist")
        services = p.config.get("services") or {}
        for tname, t in tools.items():
            role = t.get("role")
            if role and not t.get("adapter") and not services.get(role):
                p.add("names", _f(name, f"tools.{tname}"), f"service {role!r} has no adapter in nightshift.yaml services")
        for role in (f["type"].get("services") or {}).get("required") or []:
            if not services.get(role):
                p.add("names", _f(name), f"the type needs service {role!r}, which nightshift.yaml services hasn't chosen")


def _role_contract(role: str) -> dict:
    """The service role's schema (schemas/adapters/<role>.schema.json), or {}."""
    return eff.schemas().get(f"{eff.BASE}schemas/adapters/{role.replace('_', '-')}.schema.json") or {}


def rule_repos(p: Project):
    """repo_settings name only repos; each repo a repo-settings role works in has an entry;
    tool options are the ones the tool's role declares, and repo-keyed options name repos in scope.

    Which roles need repo settings and which options a role takes are schema
    annotations on the role (x-repo-settings, x-tool-options), never names in code.
    Values of the wrong shape are left to the schema rule.
    """
    repos = set(p.config.get("repos") or [])
    settings = p.config.get("repo_settings")
    settings = settings if isinstance(settings, dict) else {}
    for repo in settings:
        if repo not in repos:
            p.add("repos", "nightshift.yaml", f"repo_settings: {repo!r} isn't in repos")
    for name, f in p.factories.items():
        d = f["effective"]
        scopes = [d.get("scope")] + [a.get("scope") for a in d.get("areas") or [] if isinstance(a, dict)]
        in_scope = {place for scope in scopes if isinstance(scope, dict) for place in scope if place in repos}
        tools = d.get("tools")
        for tname, t in (tools.items() if isinstance(tools, dict) else []):
            if not isinstance(t, dict):
                continue
            contract = _role_contract(t.get("role") if isinstance(t.get("role"), str) else "")
            if contract.get("x-repo-settings"):
                for repo in sorted(in_scope - set(settings)):
                    p.add("repos", _f(name, "scope"),
                          f"repo {repo!r} has no repo_settings entry in nightshift.yaml (needed by tool {tname!r})")
            declared = contract.get("x-tool-options") or {}
            options = t.get("options")
            for opt, value in (options.items() if isinstance(options, dict) else []):
                where = _f(name, f"tools.{tname}.options.{opt}")
                if opt not in declared:
                    p.add("repos", where, f"{t.get('role')!r} tools take no option {opt!r}")
                elif declared[opt].get("keys") == "repo" and isinstance(value, dict):
                    for repo in value:
                        if repo not in in_scope:
                            p.add("repos", where, f"{repo!r} isn't a repo in this factory's scope")


def rule_task_store_home(p: Project):
    """A task store's ``home`` is project_files or a repo in ``repos`` that isn't public:
    a store in a repo publishes the tasks to anyone who can read it. Reported under ``repos``."""
    store = (p.config.get("services") or {}).get("task_store")
    home = store.get("home") if isinstance(store, dict) else None
    if home in (None, "project_files") or not isinstance(home, str):
        return
    where = "nightshift.yaml"
    if home not in (p.config.get("repos") or []):
        p.add("repos", where, f"services.task_store.home {home!r} is neither project_files nor a repo in repos")
        return
    settings = (p.config.get("repo_settings") or {}).get(home)
    if isinstance(settings, dict) and settings.get("visibility") == "public":
        p.add("repos", where, f"services.task_store.home {home!r} is a public repo: the store would publish "
                              "the tasks; use project_files")


def _merges(role) -> bool:
    """Does this service role's interface have a merge operation (its schema's operations)?"""
    ops = ((_role_contract(role if isinstance(role, str) else "").get("properties") or {})
           .get("operations") or {}).get("items") or {}
    return "merge" in (ops.get("enum") or [])


CARD_PLAN_ROOT = "factories/{factory}/plans/"


def rule_plan_home(p: Project):
    """A plan approved by merge lives in a repo every area's scope reaches, through a tool that can merge.

    Otherwise such a plan could never be approved. Which roles merge is read
    from the role schemas' operations, not named here. A plan approved on a
    card lives in project files, under the factory's own plans folder, where
    plan freeze makes its frozen copy.
    """
    repos = set(p.config.get("repos") or [])
    for name, f in p.factories.items():
        home = f["type"].get("plan_home")
        where = _f(name, "type/type.yaml")
        if isinstance(home, dict) and home.get("approved_by") == "card":
            if home.get("where") != "project_files":
                p.add("plan-home", where, f"plan_home approved_by card needs where: project_files, "
                                          f"not {home.get('where')!r}")
            path = home.get("path")
            if not (isinstance(path, str) and path.startswith(CARD_PLAN_ROOT) and ".." not in path.split("/")):
                p.add("plan-home", where, f"plan_home approved_by card needs a path under {CARD_PLAN_ROOT}, "
                                          f"not {path!r}")
            continue
        if not isinstance(home, dict) or home.get("approved_by") != "merge":
            continue
        if home.get("where") != "repo":
            p.add("plan-home", where, f"plan_home approved_by merge needs where: repo, not {home.get('where')!r}")
        d = f["effective"]
        tools = d.get("tools") if isinstance(d.get("tools"), dict) else {}
        if not any(isinstance(t, dict) and _merges(t.get("role")) for t in tools.values()):
            p.add("plan-home", where, "plan_home approved_by merge needs a tool whose service role can merge")
        areas = [a for a in d.get("areas") or [] if isinstance(a, dict)]
        for label, scope in ([(f"area {a.get('name')!r}", a.get("scope")) for a in areas]
                             or [("the factory", d.get("scope"))]):
            if not (isinstance(scope, dict) and any(place in repos for place in scope)):
                p.add("plan-home", where, f"plan_home approved_by merge needs a repo in {label}'s scope")


def rule_roles(p: Project):
    """Every area's lead is a lead agent; role files exist; each lead leads an area, in one factory only
    (status/agents.json keeps one entry per role, so two factories of one type name their own leads)."""
    lead_in: dict[str, str] = {}  # lead role -> the first factory that has it
    for name, f in p.factories.items():
        d = f["effective"]
        agents = d.get("agents") or {}
        leads_used = set()
        for a in d.get("areas") or []:
            lead = a.get("lead")
            leads_used.add(lead)
            if lead not in agents:
                p.add("roles", _f(name, f"areas.{a.get('name')}"), f"lead {lead!r} isn't in agents")
            elif agents[lead].get("kind") != "lead":
                p.add("roles", _f(name, f"areas.{a.get('name')}"), f"{lead!r} leads an area but its kind isn't lead")
        for agent, a in agents.items():
            if a.get("kind") == "lead" and agent not in leads_used:
                own = (f["type"].get("agents") or {}).get(agent) is not None
                p.add("roles", _f(name, f"agents.{agent}"), "a lead with no area" + (
                    f"; to leave out the type's lead, set agents.{agent}: null" if own else ""))
            if a.get("kind") == "lead" and lead_in.setdefault(agent, name) != name:
                p.add("roles", _f(name, f"agents.{agent}"),
                      f"factory {lead_in[agent]} has a lead {agent!r} too; give this factory's lead its own name")
            rf = a.get("role_file")
            if rf and not (f["type_dir"] / rf).is_file():
                p.add("roles", _f(name, f"agents.{agent}"), f"role file type/{rf} doesn't exist")
        kinds = {a.get("kind") for a in agents.values()}
        if "worker" in kinds and "reviewer" not in kinds:
            p.add("roles", _f(name, "agents"), "workers with no reviewer")


def known_models(config: dict) -> set:
    """nightshift.yaml models.known, else that field's default in the schema (docs/config.md)."""
    known = (config.get("models") or {}).get("known")
    if known is None:
        node, base = eff.root_node("nightshift")
        models, mbase = eff.child(node, base, "models")
        known_node, _ = eff.child(models or {}, mbase, "known")
        known = (known_node or {}).get("default") or []
    return set(known)


def _model_known(model, config) -> bool:
    return model in known_models(config)


def effective_models(d: dict, config: dict) -> dict[str, str | None]:
    """Each agent's model by the spec's one order: own, then its lead's, then models.default."""
    models = config.get("models") or {}
    default, reviewer_model = models.get("default"), models.get("reviewer")
    agents = d.get("agents") or {}
    lead_of = {}
    leads = [a.get("lead") for a in d.get("areas") or []]
    for agent in agents:
        lead_of[agent] = leads[0] if len(leads) == 1 else None
    out: dict[str, str | None] = {}

    def plain(agent):
        own = agents[agent].get("model")
        if own and own != "different-from-worker":
            return own
        lead = lead_of.get(agent)
        if lead and lead != agent and lead in agents:
            lm = agents[lead].get("model")
            if lm and lm != "different-from-worker":
                return lm
        return default

    for agent, a in agents.items():
        if a.get("model") == "different-from-worker":
            workers = [plain(w) for w, wa in agents.items() if wa.get("kind") == "worker"]
            if reviewer_model and reviewer_model not in workers:
                out[agent] = reviewer_model
            else:
                out[agent] = default
        else:
            out[agent] = plain(agent)
    return out


def rule_models(p: Project):
    """Model names exist; a reviewer never runs on a worker's model."""
    for key in ("default", "reviewer"):
        m = (p.config.get("models") or {}).get(key)
        if m and not _model_known(m, p.config):
            p.add("models", f"nightshift.yaml models.{key}", f"model {m!r} isn't in models.known")
    for name, f in p.factories.items():
        d = f["effective"]
        agents = d.get("agents") or {}
        for agent, a in agents.items():
            for field in ("model", "subagent_model"):
                m = a.get(field)
                if m and m != "different-from-worker" and not _model_known(m, p.config):
                    p.add("models", _f(name, f"agents.{agent}.{field}"),
                          f"model {m!r} isn't declared in nightshift.yaml models")
            if a.get("subagent_model") and a.get("kind") != "lead":
                p.add("models", _f(name, f"agents.{agent}.subagent_model"), "only leads set subagent_model")
        eff_models = effective_models(d, p.config)
        workers = {eff_models[w] for w, a in agents.items() if a.get("kind") == "worker"}
        for agent, a in agents.items():
            if a.get("kind") == "reviewer" and eff_models[agent] in workers:
                p.add("models", _f(name, f"agents.{agent}"),
                      f"reviewer runs on {eff_models[agent]!r}, the same model as a worker")


def rule_other_model(p: Project):
    """A tool for another model is granted only to leads."""
    for name, f in p.factories.items():
        d = f["effective"]
        tools = d.get("tools") or {}
        for agent, a in (d.get("agents") or {}).items():
            for grant in a.get("tools") or []:
                t = tools.get(grant.split(":")[0]) or {}
                if t.get("role") == "other_model" and a.get("kind") != "lead":
                    p.add("other-model", _f(name, f"agents.{agent}.tools"),
                          f"{grant!r} reaches another model; only a lead may hold it")


def rule_actions(p: Project):
    """Every action names a registry entry; every auto one is checkable and undoable."""
    for name, f in p.factories.items():
        effects = f["effects"]
        for action, mode in (f["effective"].get("actions") or {}).items():
            entry = effects.get(action)
            if entry is None:
                p.add("actions", _f(name, f"actions.{action}"), "no such effect in the registry")
                continue
            if mode != "auto":
                continue
            if entry.get("never_auto"):
                p.add("auto-effects", _f(name, f"actions.{action}"), "the registry marks it never_auto")
            if not entry.get("undo"):
                p.add("auto-effects", _f(name, f"actions.{action}"), "auto, but the registry gives no undo")
            if not entry.get("verified_when") or entry.get("verifiable", True) is False:
                p.add("auto-effects", _f(name, f"actions.{action}"), "auto, but it can't be checked")


def rule_rollback_window(p: Project):
    """A factory may only shorten its type's rollback window, from either key (host plan, D: the window
    moves to the effect). Reported under auto-effects: the window bounds the one auto rollback."""
    from . import host
    for name, f in p.factories.items():
        try:
            type_min, _ = host.window_of(f["type"])
            cap = type_min if type_min is not None else host.DEFAULT_WINDOW_MIN
            for key, value in host._set_values(f["effective"]):
                if host.minutes(value, key) > cap:
                    p.add("auto-effects", _f(name, key),
                          f"rollback window {value} is longer than the type's ({cap} minutes): a factory may only shorten it")
        except NsError:
            continue  # a malformed duration is the schema rule's finding


def rule_registry(p: Project):
    """A type registry only tightens core entries, and never redefines a core name."""
    for name, f in p.factories.items():
        reg = _f(name, "type/" + str(f["type"].get("registry", "")))
        for effect, entry in (f["type_registry"] or {}).items():
            if not isinstance(entry, dict):
                continue
            full = "name" in entry
            if full and effect in p.core_registry:
                p.add("registry", reg, f"{effect}: a full entry reuses a core name; only tightening is allowed")
            elif not full and effect not in p.core_registry:
                p.add("registry", reg, f"{effect}: tightens an entry the core doesn't have")
            elif full and entry.get("name") != effect:
                p.add("registry", reg, f"{effect}: its name field says {entry.get('name')!r}")


# --- scopes -----------------------------------------------------------------


def _seg_overlap(a: str, b: str) -> bool:
    """Can some single path segment match both glob segments (*, ?, [..] as one char)?"""
    a, b = _seg_tokens(a), _seg_tokens(b)
    memo = {}

    def go(i, j):
        if (i, j) in memo:
            return memo[(i, j)]
        if i == len(a) and j == len(b):
            r = True
        elif i < len(a) and a[i] == "*":
            r = go(i + 1, j) or (j < len(b) and (go(i, j + 1) if b[j] != "*" else go(i + 1, j) or go(i, j + 1)))
        elif j < len(b) and b[j] == "*":
            r = go(i, j + 1) or (i < len(a) and go(i + 1, j))
        elif i < len(a) and j < len(b):
            r = (a[i] == b[j] or a[i] == "?" or b[j] == "?") and go(i + 1, j + 1)
        else:
            r = False
        memo[(i, j)] = r
        return r

    return go(0, 0)


def _seg_tokens(seg: str) -> list[str]:
    out, k = [], 0
    while k < len(seg):
        if seg[k] == "[" and "]" in seg[k + 1:]:
            out.append("?")
            k = seg.index("]", k + 1) + 1
        else:
            out.append(seg[k])
            k += 1
    return out


def bad_pattern(pattern: str) -> bool:
    """A scope pattern that could leave its place: absolute, or with a '..' segment."""
    return pattern.startswith(("/", "\\")) or ".." in pattern.replace("\\", "/").split("/")


def _segs(pattern: str) -> list[str]:
    return [s for s in pattern.strip("/").split("/") if s not in ("", ".")]


def globs_overlap(a: str, b: str) -> bool:
    """Can one path match both patterns? ``**`` is any number of segments.

    A bad pattern (absolute, or with '..') counts as overlapping everything.
    """
    if bad_pattern(a) or bad_pattern(b):
        return True
    sa, sb = _segs(a), _segs(b)
    memo = {}

    def go(i, j):
        if (i, j) in memo:
            return memo[(i, j)]
        if i == len(sa) and j == len(sb):
            r = True
        elif i < len(sa) and sa[i] == "**":
            r = go(i + 1, j) or (j < len(sb) and go(i, j + 1))
        elif j < len(sb) and sb[j] == "**":
            r = go(i, j + 1) or (i < len(sa) and go(i + 1, j))
        elif i < len(sa) and j < len(sb):
            r = _seg_overlap(sa[i], sb[j]) and go(i + 1, j + 1)
        else:
            r = False
        memo[(i, j)] = r
        return r

    return go(0, 0)


def glob_within(inner: str, outer: str) -> bool:
    """Is every path ``inner`` matches also matched by ``outer``? Conservative: False when unsure."""
    if bad_pattern(inner) or bad_pattern(outer):
        return False
    si, so = _segs(inner), _segs(outer)
    memo = {}

    def go(i, j):
        if (i, j) in memo:
            return memo[(i, j)]
        if j == len(so):
            r = i == len(si)
        elif so[j] == "**":
            r = go(i, j + 1) or (i < len(si) and go(i + 1, j))
        elif i == len(si):
            r = False
        elif si[i] == "**":
            r = False
        else:
            seg_ok = si[i] == so[j] or (not any(c in si[i] for c in "*?[") and fnmatch.fnmatchcase(si[i], so[j])) \
                or so[j] == "*"
            r = seg_ok and go(i + 1, j + 1)
        memo[(i, j)] = r
        return r

    return go(0, 0)


def _place_key(place: str, tools: dict, repos: set, factory: str) -> str:
    """A place as overlap is judged: a repo by name, a tool by its connector or service role. A calendar
    belongs to its factory (docs/adapters.md, "calendar"), so one name in two factories is two calendars."""
    if place in repos:
        return f"repo:{place}"
    t = tools.get(place) or {}
    if t.get("connector"):
        return f"connector:{t['connector']}"
    if t.get("role") == "calendar":
        return f"calendar:{factory}"
    if t.get("role"):
        return f"service:{t['role']}"
    return f"place:{place}"


def _scope_overlaps(f1: str, s1: dict, t1: dict, f2: str, s2: dict, t2: dict, repos: set) -> list[str]:
    hits = []
    for p1, pats1 in (s1 or {}).items():
        for p2, pats2 in (s2 or {}).items():
            if _place_key(p1, t1, repos, f1) != _place_key(p2, t2, repos, f2):
                continue
            for a in pats1 or []:
                for b in pats2 or []:
                    if globs_overlap(a, b):
                        hits.append(f"{p1}:{a} and {p2}:{b}")
    return hits


def rule_area_overlap(p: Project):
    """Area scopes never overlap inside or across factories, and lie inside their factory's scope."""
    repos = set(p.config.get("repos") or [])
    areas = []  # (factory, area name, scope, tools)
    for name, f in p.factories.items():
        d = f["effective"]
        tools = d.get("tools") or {}
        fscope = d.get("scope")
        for a in d.get("areas") or []:
            areas.append((name, a.get("name"), a.get("scope") or {}, tools))
            if fscope is None:
                continue
            for place, pats in (a.get("scope") or {}).items():
                if place not in fscope:
                    p.add("area-overlap", _f(name, f"areas.{a.get('name')}"), f"place {place!r} isn't in the factory's scope")
                    continue
                for pat in pats or []:
                    if not any(glob_within(pat, outer) for outer in fscope[place]):
                        p.add("area-overlap", _f(name, f"areas.{a.get('name')}"),
                              f"{place}:{pat} isn't inside the factory's scope")
    for i in range(len(areas)):
        for j in range(i + 1, len(areas)):
            f1, a1, s1, t1 = areas[i]
            f2, a2, s2, t2 = areas[j]
            for hit in _scope_overlaps(f1, s1, t1, f2, s2, t2, repos):
                p.add("area-overlap", _f(f1, f"areas.{a1}"), f"overlaps {f2} area {a2}: {hit}")


def rule_calendars(p: Project):
    """Two calendar names in one factory's scope that give the same folder are refused, as a
    ``names`` finding (calendar plan: each entry's folder comes from its calendar's name,
    nslib.calendar.folder)."""
    from .calendar import folder
    for name, f in p.factories.items():
        d = f["effective"]
        tools = d.get("tools") or {}
        places = [t for t, v in tools.items() if isinstance(v, dict) and v.get("role") == "calendar"]
        scopes = [d.get("scope") or {}] + [a.get("scope") or {} for a in d.get("areas") or []]
        names = sorted({str(n) for s in scopes for t in places for n in (s.get(t) or [])})
        seen: dict[str, str] = {}
        for n in names:
            try:
                key = folder(n)
            except UsageError:
                p.add("names", _f(name, "scope"), f"calendar {n!r} has no letters or digits to make a folder from")
                continue
            if key in seen:
                p.add("names", _f(name, "scope"),
                      f"calendars {seen[key]!r} and {n!r} give the same folder {key!r}; rename one")
            else:
                seen[key] = n


def rule_relay(p: Project):
    """nightshift.yaml's relay block serves known routes, the three built ones included, and every
    relay route a factory's tool or grant names is one it serves (relay plan, T4). A reserved host
    route (S15) counts as served; with no host set up it is noted as needing one. Findings go under the existing rule ids:
    the block's under ``schema``, a route a tool or grant names under ``roles``."""
    from .relay import BUILT, RESERVED
    relay = p.config.get("relay")
    served = None
    if isinstance(relay, dict):
        served = [r for r in relay.get("routes") or [] if isinstance(r, str)]
        for r in served:
            if r not in BUILT + RESERVED:
                p.add("schema", "nightshift.yaml", f"relay route {r!r} isn't one the relay has "
                                                  f"({', '.join(BUILT + RESERVED)})")
        for r in BUILT:
            if r not in served:
                p.add("schema", "nightshift.yaml", f"the relay block lacks the {r} route, which every relay serves")
        url = str(relay.get("url") or "")
        if not url.startswith("https://") or any(c.isspace() for c in url):
            p.add("schema", "nightshift.yaml", "the relay's url must be one https address")
    elif relay is not None:
        p.add("schema", "nightshift.yaml", "relay must be a block with url, version and routes")

    def need(route, where, hosted=True):
        if served is None:
            p.add("roles", where, f"relay route {route!r} is named, but nightshift.yaml has no relay block")
        elif route not in served:
            p.add("roles", where, f"the relay doesn't serve route {route!r} (nightshift.yaml relay.routes)")
        elif route in RESERVED and not hosted:
            p.notes.append({"rule": "roles", "path": where,
                            "message": f"relay route {route!r} is a host route: it needs a host set up (a host "
                                       "adapter in services or the factory's tools), and until then the relay "
                                       "answers it \"not built\""})

    project_host = bool((p.config.get("services") or {}).get("host")) if isinstance(p.config.get("services"), dict) else False
    for name, f in p.factories.items():
        d = f["effective"]
        tools = d.get("tools") or {}
        hosted = project_host or any(isinstance(v, dict) and v.get("role") == "host" and v.get("adapter")
                                     for v in tools.values())
        relayed = {t for t, v in tools.items() if isinstance(v, dict) and v.get("via") == "relay"}
        for t in sorted(relayed):
            for route in tools[t].get("routes") or []:
                need(route, _f(name, f"tools.{t}"), hosted)
        for agent, a in (d.get("agents") or {}).items():
            for grant in (a.get("tools") if isinstance(a, dict) else None) or []:
                tool, _, route = str(grant).partition(":")
                if route and tool in relayed:
                    need(route, _f(name, f"agents.{agent}.tools"), hosted)


# --- inputs, provides ---------------------------------------------------------


def rule_primary(p: Project):
    """Inputs that more than one factory or area could take have exactly one primary."""
    entries = []
    for name, f in p.factories.items():
        for k, item in enumerate(f["effective"].get("intake") or []):
            entries.append((name, k, item))
    groups: list[list] = []
    for e in entries:
        for g in groups:
            if any(_inputs_overlap(e[2], o[2]) for o in g):
                g.append(e)
                break
        else:
            groups.append([e])
    for g in groups:
        if len(g) < 2:
            continue
        primaries = [e for e in g if e[2].get("primary")]
        if len(primaries) != 1:
            names = ", ".join(f"{e[0]} intake[{e[1]}] {e[2].get('kind')}" for e in g)
            p.add("primary", _f(g[0][0], f"intake[{g[0][1]}]"),
                  f"{len(primaries)} primaries among overlapping inputs ({names}); exactly one must be primary")


def _inputs_overlap(a: dict, b: dict) -> bool:
    if a.get("kind") != b.get("kind"):
        return False
    if not set(a.get("from") or []) & set(b.get("from") or []):
        return False
    ma, mb = set(a.get("match") or []), set(b.get("match") or [])
    return not ma or not mb or bool(ma & mb)


_PROVIDED_REF = re.compile(r"^([a-z][a-z0-9_]*(?:-[a-z0-9_]+)*):([a-z][a-z0-9_]*(?:-[a-z0-9_]+)*)$")
_NOT_A_FACTORY = {"decision"}  # docs/plan-tasks.md: decision:<id>


def _tasks(p: Project, name: str, f: dict):
    """(where, fields or None, problem) for each of a factory's tasks, from the task store it uses: its task
    files, or, for a store kept another way, the store's own ``list`` and ``get``."""
    from . import NsError, adapters
    store = next((t["adapter"] for t in (f["effective"].get("tools") or {}).values()
                  if isinstance(t, dict) and t.get("role") == "task_store" and t.get("adapter")), None)
    chosen = (p.config.get("services") or {}).get("task_store")
    store = store or (chosen.get("adapter") if isinstance(chosen, dict) else chosen)
    folder = None
    if isinstance(store, str):
        try:
            folder = adapters.find("task_store", store)
        except NsError:
            pass  # not installed: another rule's finding
    if folder is None or (adapters.manifest(folder).get("capabilities") or {}).get("reached_via", "files") == "files":
        tasks = f["dir"] / "tasks"
        for t in sorted(tasks.glob("*.md")) if tasks.is_dir() else []:
            try:
                yield f"tasks/{t.name}", eff.split_front_matter(t.read_text(encoding="utf-8"))[0], None
            except eff.YamlError as e:
                yield f"tasks/{t.name}", None, str(e)
        return
    ctx = records.make_ctx(p.root, command="config validate")  # reads only, in no role
    try:
        call = adapters.load(folder).cli
        for row in call(["list", "--factory", name], ctx)["tasks"]:
            yield f"task {row['id']}", call(["get", row["id"], "--factory", name], ctx)["task"], None
    except (NsError, OSError) as exc:
        yield "task store", None, f"the task store can't be read: {exc}"


def rule_provides(p: Project):
    """Inputs from another factory name one that exists; tasks depend only on names it provides."""
    names = set(p.factories)
    for name, f in p.factories.items():
        for k, item in enumerate(f["effective"].get("intake") or []):
            for src in item.get("from") or []:
                if src.startswith("factory:") and src.split(":", 1)[1] not in names:
                    p.add("provides", _f(name, f"intake[{k}]"), f"{src}: no such factory")
        for where, fields, problem in _tasks(p, name, f):
            if problem:
                p.add("provides", _f(name, where), problem)
                continue
            refs = list(fields.get("depends") or []) + list(fields.get("waits_on") or [])
            refs += [f"{l.get('factory')}:" for l in fields.get("links") or [] if isinstance(l, dict)]
            for ref in refs:
                if not isinstance(ref, str):
                    continue
                m = _PROVIDED_REF.match(ref)
                if ref.endswith(":") and ref[:-1] not in names:
                    p.add("provides", _f(name, where), f"links to factory {ref[:-1]!r}, which doesn't exist")
                if not m or m.group(1) in _NOT_A_FACTORY:
                    continue
                other, what = m.groups()
                if other not in names:
                    p.add("provides", _f(name, where), f"depends on {ref}: no factory {other!r}")
                elif what not in (p.factories[other]["effective"].get("provides") or []):
                    p.add("provides", _f(name, where), f"depends on {ref}: {other} doesn't provide {what!r}")


# --- principles, schedules, lock, secrets --------------------------------------

_PRINCIPLE_ID = re.compile(r"^\s*(?:\|\s*|[-*]\s+|#+\s+)?\**([A-Z]{1,4}[0-9]+)\**\s*(?:\||[.:)\s]|$)")


def principle_ids(text: str) -> list[str]:
    """Ids a principles file defines: the first cell of a table row, a list item or a heading."""
    ids = []
    for line in text.splitlines():
        m = _PRINCIPLE_ID.match(line)
        if m:
            ids.append(m.group(1))
    return ids


def rule_principles(p: Project):
    """The principle pack exists and defines ids; ids are unique; left-out ids exist."""
    project_file = p.root / "principles.md"
    project_ids = principle_ids(project_file.read_text(encoding="utf-8")) if project_file.is_file() else []
    for dup in sorted({i for i in project_ids if project_ids.count(i) > 1}):
        p.add("principles", "principles.md", f"{dup} is defined twice")
    for name, f in p.factories.items():
        pack = f["type"].get("principle_pack")
        if not pack:
            continue
        path = f["type_dir"] / pack
        if not path.is_file():
            p.add("principles", _f(name, f"type/{pack}"), "the type's principle pack is missing")
            continue
        ids = principle_ids(path.read_text(encoding="utf-8"))
        if not ids:
            p.add("principles", _f(name, f"type/{pack}"), "the principle pack defines no ids")
        for dup in sorted({i for i in ids if ids.count(i) > 1}):
            p.add("principles", _f(name, f"type/{pack}"), f"{dup} is defined twice")
        for clash in sorted(set(ids) & set(project_ids)):
            p.add("principles", _f(name, f"type/{pack}"), f"{clash} is also a project principle id")
        for ex in (f["lock"] or {}).get("excluded_principles") or []:
            if ex.get("id") not in ids:
                p.add("principles", _f(name, "type.lock.yaml"), f"leaves out {ex.get('id')!r}, which the pack doesn't define")


def _zone_ok(zone: str) -> bool:
    try:
        from zoneinfo import ZoneInfo, available_timezones
    except ImportError:  # pragma: no cover - Python < 3.9
        return True
    zones = available_timezones()
    if zones:
        return zone in zones or zone == "UTC"
    try:
        ZoneInfo(zone)
        return True
    except Exception:
        return zone == "UTC"


def rule_schedules(p: Project):
    """Schedules name a real time zone; the steward runs before the daily report."""
    tz = p.config.get("time_zone")
    if tz and not _zone_ok(tz):
        p.add("schedules", "nightshift.yaml time_zone", f"unknown time zone {tz!r}")
    steward, report = p.config.get("steward"), p.config.get("daily_report")
    if isinstance(steward, str) and isinstance(report, str) and not steward < report:
        p.add("schedules", "nightshift.yaml steward", f"the steward ({steward}) must run before the daily report ({report})")
    for name, f in p.factories.items():
        for k, t in enumerate(f["effective"].get("triggers") or []):
            if t.get("kind") != "schedule":
                continue
            cron = t.get("cron") or ""
            m = re.match(r"^CRON_TZ=(\S+) ", cron)
            if not m:
                p.add("schedules", _f(name, f"triggers[{k}]"), "a schedule must start with CRON_TZ=<zone>")
            elif not _zone_ok(m.group(1)):
                p.add("schedules", _f(name, f"triggers[{k}]"), f"unknown time zone {m.group(1)!r}")


def rule_lock(p: Project):
    """type.lock.yaml matches the pinned type/: tree hash, name and version."""
    for name, f in p.factories.items():
        lock = f["lock"]
        if not lock:
            continue
        actual = digest_tree(f["type_dir"])
        if lock.get("hash") != actual:
            p.add("lock", _f(name, "type.lock.yaml"), f"hash doesn't match type/ (type/ hashes to {actual[:4]})")
        if lock.get("type") != f["type"].get("type") or str(lock.get("version")) != str(f["type"].get("version")):
            p.add("lock", _f(name, "type.lock.yaml"), "type or version differs from type/type.yaml")
        major = _skill_major(p.config.get("skill"))
        tm = f["type"].get("skill_major")
        if major is not None and tm is not None and tm != major:
            p.add("lock", _f(name, "type/type.yaml"), f"written for skill major {tm}, the project runs {major}")


def _skill_major(skill) -> int | None:
    m = re.match(r"^\S+ ([0-9]+)\.", skill or "")
    return int(m.group(1)) if m else None


def config_files(root: Path) -> list[Path]:
    root = Path(root)
    out = [root / "nightshift.yaml", root / "principles.md"]
    for pattern in ("rules/**/*", "factories/*/factory.yaml", "factories/*/type.lock.yaml", "factories/*/type/**/*"):
        out += sorted(root.glob(pattern))
    return [x for x in out if x.is_file()]


def rule_secrets(p: Project):
    """No config file holds a secret."""
    for f in scan_secrets(config_files(p.root), base=p.root):
        p.add("secrets", f"{f['path']}:{f['line']}", f"looks like a secret ({f['kind']})")


def rule_end(p: Project):
    """An end leaves no other factory waiting on what the ended one provides, unless it hands work over.

    Part of the ``provides`` rule: its findings carry that rule id.

    A task of another factory that links to a task of the ended one (waits on it) needs that task handed
    to its factory; one that depends on ``<ended>:<provides name>`` needs the end to hand some task to its
    factory.
    """
    for gone, end in p.ending.items():
        handed = {t.get("task"): t.get("to") for t in end.get("tasks") or []}
        given_to = set(handed.values())
        provides = set(p.factories.get(gone, {}).get("effective", {}).get("provides") or [])
        for name, f in p.factories.items():
            if name in p.ending:
                continue
            for where, fields, problem in _tasks(p, name, f):
                if problem:
                    continue  # rule_provides reports it
                if fields.get("stage") == "done" or fields.get("closed_reason"):
                    continue
                for ref in list(fields.get("depends") or []) + list(fields.get("waits_on") or []):
                    other, _, what = str(ref).partition(":")
                    if other == gone and what in provides and name not in given_to:
                        p.add("provides", _f(name, where),
                              f"depends on {ref}, which ending {gone} takes away, and the end hands no task to {name}")
                for link in fields.get("links") or []:
                    if isinstance(link, dict) and link.get("factory") == gone and handed.get(link.get("task"), name) != name:
                        p.add("provides", _f(name, where),
                              f"waits on {gone}:{link.get('task')}, and the end doesn't hand that task to {name}")


RULES = [rule_schema, rule_names, rule_repos, rule_task_store_home, rule_plan_home, rule_roles, rule_area_overlap,
         rule_calendars, rule_relay, rule_provides, rule_primary,
         rule_principles, rule_models, rule_other_model, rule_actions, rule_rollback_window, rule_registry,
         rule_schedules, rule_lock, rule_secrets, rule_end]
RULE_IDS = ["schema", "names", "repos", "plan-home", "roles", "area-overlap", "provides", "primary", "principles", "models",
            "other-model", "actions", "auto-effects", "registry", "schedules", "lock", "secrets"]


def validate(root, factory: str | None = None, change: str | None = None) -> dict:
    """Run every rule. ``factory`` limits findings to that factory and the project files.

    Overlap and primaries are judged across all factories either way.
    Result: findings, checked_hash, rules (the rule ids checked).
    """
    ending = {}
    if change:
        from .apply import end_blocks
        ending = {b["factory"]: b for b in end_blocks(eff.read_change(root, change)[0])}
    with eff.overlay(root, change) as r:
        p = Project(r, ending)
        if factory is not None and factory not in p.factories and not any(
                x["path"].startswith(_f(factory)) for x in p.findings):
            raise NotFound(f"no factory {factory!r}")
        for rule in RULES:
            try:
                rule(p)
            except Exception as exc:  # noqa: BLE001 - one bad value must not hide the other findings
                p.add(rule.__name__.removeprefix("rule_").replace("_", "-"), "(validator)",
                      f"this rule couldn't finish ({type(exc).__name__}); fix the schema findings first")
        hashes = {"(project)": eff.rules_hash(p.config)}
        for name, f in p.factories.items():
            rules = dict(f["effective"])
            rules["effects"] = f["effects"]
            hashes[name] = eff.rules_hash(rules)
    findings, notes = p.findings, p.notes
    if factory is not None:
        mine = _f(factory)
        findings = [x for x in findings if x["path"].startswith(mine + "/") or x["path"] == mine
                    or not x["path"].startswith("factories/") or mine in x["message"]]
        notes = [x for x in notes if x["path"].startswith(mine + "/")]
        checked = hashes.get(factory) or digest("")
    else:
        checked = digest("".join(f"{k}\t{v}\n" for k, v in sorted(hashes.items())))
    out = {"findings": findings, "checked_hash": checked, "rules": RULE_IDS}
    if notes:
        out["notes"] = notes
    return out


def report_text(result: dict) -> str:
    """The validator output as it goes into a change file."""
    n = len(result["findings"])
    lines = [f"{len(result['rules'])} rules checked, {n} finding{'s' if n != 1 else ''}. "
             f"Checked hash {result['checked_hash']}."]
    for x in result["findings"]:
        lines.append(f"- {x['rule']}: {x['path']}: {x['message']}")
    return "\n".join(lines)


def write_into_change(root, change_id: str, result: dict, run: str | None) -> str:
    """Put the validator block into the change's front matter and its output into the body.

    The change file is the one record the change path rewrites as it goes
    (docs/formats.md, Change); a re-run replaces the earlier block.
    """
    path = eff.find_change(root, change_id)
    text = path.read_text(encoding="utf-8")
    passed = not result["findings"]
    summary = report_text(result).splitlines()[0]
    block = {"passed": passed, "output": summary}
    if run:
        block["run"] = run
    line = "validator: " + _flow_map(block)
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise UsageError(f"{path.name} has no front matter")
    end = next((k for k in range(1, len(lines)) if lines[k].strip() == "---"), None)
    if end is None:
        raise UsageError(f"{path.name}: front matter has no closing ---")
    # Drop an indented validator block left by a hand-written file.
    cleaned, skip = [], False
    for l in lines[1:end]:
        if l.startswith("validator:"):
            skip = True
            continue
        if skip and (l.startswith(" ") or not l.strip()):
            continue
        skip = False
        cleaned.append(l)
    front = cleaned + [line]
    body = "\n".join(lines[end + 1:])
    marker = "\n## Validator output\n"
    if marker in "\n" + body:
        body = ("\n" + body).split(marker)[0].lstrip("\n")
    body = body.rstrip("\n") + "\n" + marker + "\n" + report_text(result) + "\n"
    path.write_text("---\n" + "\n".join(front) + "\n---\n" + body, encoding="utf-8")
    return path.relative_to(Path(root)).as_posix()


def _flow_map(d: dict) -> str:
    parts = []
    for k, v in d.items():
        parts.append(f"{k}: {json.dumps(v)}" if not isinstance(v, bool) else f"{k}: {'true' if v else 'false'}")
    return "{" + ", ".join(parts) + "}"


# --------------------------------------------------------------------------
# check-hash


def _approved_copies(root: Path) -> dict[str, tuple[str, str]]:
    """{relative path: (hash of the approved copy, ledger event id)}, the newest per path.

    ledger.events gives change events oldest first and stops on an unreadable
    one (exit 1), so a later approval always wins and none is skipped.
    """
    out: dict[str, tuple[str, str]] = {}
    for ev in ledger.events(root, kind="change"):
        _, body = records.read(Path(root) / ev["path"])
        for rel, text in eff.files_from_body(body).items():
            out[rel] = (digest(text), str(ev.get("id") or Path(ev["path"]).stem))
    return out


def running_skill_version() -> str | None:
    v = eff.SKILL / "VERSION"
    return v.read_text(encoding="utf-8").strip() if v.is_file() else None


def check_hash(root, factory: str | None = None) -> dict:
    """Compare config files with the last approved copies in the ledger; NeedsOwner on a mismatch."""
    root = Path(root)
    approved = _approved_copies(root)
    config = eff.read_yaml(root / "nightshift.yaml")
    names = [factory] if factory else list((config or {}).get("factories") or [])
    files = ["nightshift.yaml"] if not factory else []
    for name in names:
        if not eff.factory_dir(root, name).is_dir():
            raise NotFound(f"no factory {name!r}")
        files += [f"factories/{name}/factory.yaml", f"factories/{name}/type.lock.yaml"]
    mismatches = []
    for rel in files:
        current = digest_file(root / rel) if (root / rel).is_file() else None
        want = approved.get(rel)
        if want is None or current != want[0]:
            mismatches.append({"file": rel, "approved": want[0] if want else None,
                               "event": want[1] if want else None, "current": current})
    for name in names:
        lock = eff.read_yaml_if(root / _f(name, "type.lock.yaml")) or {}
        tdir = eff.factory_dir(root, name) / "type"
        current = digest_tree(tdir) if tdir.is_dir() else None
        if lock.get("hash") != current:
            mismatches.append({"file": f"factories/{name}/type/", "approved": lock.get("hash"),
                               "event": None, "current": current})
    skill = running_skill_version()
    major = _skill_major((config or {}).get("skill"))
    if skill and major is not None and not factory:
        running = int(skill.split(".")[0])
        if running != major:
            mismatches.append({"file": "nightshift.yaml skill", "approved": str(major), "event": None,
                               "current": str(running)})
    if mismatches:
        err = NeedsOwner(f"{len(mismatches)} file(s) differ from the approved copy")
        err.result = {"matches": False, "mismatches": mismatches}
        raise err
    return {"matches": True}


# --------------------------------------------------------------------------
# Command line: config validate, config check-hash


def cli(argv: list[str], ctx) -> dict:
    argv = list(argv)
    if not argv or argv[0] not in ("validate", "check-hash"):
        raise UsageError("usage: config validate (--factory NAME | --all) [--change ID] [--write-into-change]"
                         " | config check-hash (--factory NAME | --all)")
    sub, argv = argv[0], argv[1:]
    root = eff._ctx(ctx, "root", "nightshift")
    factory = eff.take(argv, "--factory")
    every = eff.take(argv, "--all", has_value=False)
    if bool(factory) == bool(every):
        raise UsageError(f"config {sub} needs exactly one of --factory NAME and --all")
    if sub == "check-hash":
        eff.no_more(argv)
        return check_hash(root, factory)
    change = eff.take(argv, "--change")
    write = eff.take(argv, "--write-into-change", has_value=False)
    eff.no_more(argv)
    if write and not change:
        raise UsageError("--write-into-change needs --change")
    result = validate(root, factory, change)
    out = {"findings": result["findings"], "checked_hash": result["checked_hash"]}
    if result.get("notes"):
        out["notes"] = result["notes"]
    if write:
        out["change_file"] = write_into_change(root, change, result, eff._ctx(ctx, "run"))
    if result["findings"]:
        err = CheckFailed(f"{len(result['findings'])} validator finding(s)")
        err.result = out
        raise err
    return out
