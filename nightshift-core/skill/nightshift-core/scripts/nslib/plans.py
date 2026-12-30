"""Plans approved on a card: plan freeze and plan check (docs/cli.md, "plan").

A plan whose home is project files lives in ``factories/<factory>/plans/<slug>/``,
where its lead drafts design.md, work-plan.md and decisions.md. Before asking
for approval the lead freezes it: ``plan freeze`` copies the three files into
``v<N>/`` (N is the plan's ``version``), which is never written again, and
prints the hashes of ``v<N>/design.md`` and ``v<N>/work-plan.md`` for the
request's ``hashes``. decisions.md is copied for the record but not hashed, so
decisions logged while the card waits don't void it.

When the owner answers the card, the orchestrator runs ``plan check`` before
it writes the approval: it hashes the frozen files again and compares them
with the request. A changed file voids the approval (exit 1, naming it).

The task table is checked with the parser ``tasks from-plan`` uses (the
``from_plan.py`` beside the factory's task store adapter), so a table that
from-plan would refuse fails here, before the card is sent.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import tempfile
from pathlib import Path

from . import CheckFailed, NotEnabled, NotFound, Refused, UsageError, adapters, hashing, records

FILES = ("design.md", "work-plan.md", "decisions.md")
HASHED = {"design.md": "design", "work-plan.md": "work-plan"}  # file -> its name in the request's hashes
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


# --------------------------------------------------------------------------
# Paths

def plan_dir(root, factory: str, slug: str) -> Path:
    records.check_name(factory, "factory")
    if not isinstance(slug, str) or not SLUG.match(slug):
        raise UsageError(f"bad slug {slug!r}: lowercase letters, digits and single hyphens")
    return Path(root) / "factories" / factory / "plans" / slug


def frozen_dir(root, factory: str, slug: str, version: int) -> Path:
    if not isinstance(version, int) or version < 1:
        raise UsageError("a plan version starts at 1")
    return plan_dir(root, factory, slug) / f"v{version}"


def file_hashes(folder: Path) -> list[dict]:
    """The request's ``hashes`` for a frozen folder: one entry per hashed file, in FILES order."""
    out = []
    for name, key in HASHED.items():
        p = folder / name
        if not p.is_file():
            raise NotFound(f"no {name} in {folder.name}/")
        out.append({"effect": key, "hash": hashing.digest_file(p)})
    return out


# --------------------------------------------------------------------------
# The task table, through from-plan's own parser

def _from_plan(ctx, factory):
    """(from_plan module, task store adapter module) for the factory's task store."""
    _, folder, _, module = adapters.resolve(ctx, "task_store", factory)
    path = Path(folder) / "from_plan.py"
    if not path.is_file():
        raise NotEnabled("the task store adapter has no from_plan.py, so the task table can't be checked")
    spec = importlib.util.spec_from_file_location("ns_task_store_from_plan", path)
    fp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fp)
    return fp, module


def check_table(ctx, factory: str, area, text: str) -> None:
    """Refuse (exit 1, with findings) a task table that ``tasks from-plan`` would refuse."""
    fp, store = _from_plan(ctx, factory)
    from .validate import glob_within, globs_overlap
    kinds = getattr(store, "type_task_kinds", lambda root, f: [])(ctx.root, factory)
    scope, provides = getattr(store, "plan_limits", lambda root, f, a: (None, None))(ctx.root, factory, area)
    try:
        rows = fp.read_table(text)
    except UsageError as exc:
        err = CheckFailed(f"work-plan.md: {exc}")
        err.result = {"findings": [{"row": None, "problem": str(exc)}]}
        raise err from None
    findings = fp.check_table(rows, globs_overlap, fp.KINDS + tuple(kinds), list(scope or {}))
    if provides is not None:
        findings += fp.check_limits(rows, scope, provides, glob_within)
    if findings:
        err = CheckFailed(f"{len(findings)} problem(s) in the task table; nothing frozen")
        err.result = {"findings": findings}
        raise err


# --------------------------------------------------------------------------
# plan freeze

def _version(fields: dict, name: str) -> int:
    v = fields.get("version")
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise CheckFailed(f"{name} has no version (a whole number from 1) in its front matter")
    return v


def _lead_of(ctx, factory, lead_number) -> dict:
    agent = records.find_agent(ctx.root, ctx.role) if ctx.role else None
    if not agent or agent.get("kind") != "lead" or agent.get("factory") != factory:
        raise Refused(f"only a lead of factory {factory!r} (in status/agents.json) freezes its plans")
    records.check_lead_number(ctx, lead_number)
    return agent


def freeze(ctx, factory: str, slug: str, lead_number) -> dict:
    draft = plan_dir(ctx.root, factory, slug)
    agent = _lead_of(ctx, factory, lead_number)
    for name in FILES:
        if not (draft / name).is_file():
            raise NotFound(f"no {name} in factories/{factory}/plans/{slug}/")
    design, _ = records.read(draft / "design.md")
    work, _ = records.read(draft / "work-plan.md")
    version = _version(design, "design.md")
    if _version(work, "work-plan.md") != version:
        raise CheckFailed(f"design.md says version {version}, work-plan.md says {work.get('version')}")
    for name, fields in (("design.md", design), ("work-plan.md", work)):
        if fields.get("plan") not in (None, slug):
            raise CheckFailed(f"{name} names plan {fields.get('plan')!r}, not {slug!r}")
    if design.get("factory") not in (None, factory):
        raise CheckFailed(f"design.md names factory {design.get('factory')!r}, not {factory!r}")
    if design.get("lead") not in (None, ctx.role):
        raise Refused(f"design.md names lead {design.get('lead')!r}; only that lead freezes it")
    target = draft / f"v{version}"
    if target.exists():
        raise Refused(f"v{version}/ exists already: a frozen version is never rewritten; raise the version")

    check_table(ctx, factory, agent.get("area"), (draft / "work-plan.md").read_text(encoding="utf-8"))

    # Copy into a temporary folder beside the target, then rename it: v<N>/ appears whole or not at all.
    tmp = Path(tempfile.mkdtemp(prefix=f".v{version}-", dir=draft))
    try:
        for name in FILES:
            shutil.copyfile(draft / name, tmp / name)
        if target.exists():  # someone froze it meanwhile
            raise Refused(f"v{version}/ exists already: a frozen version is never rewritten")
        os.rename(tmp, target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return {"path": records.rel(ctx, target), "version": version, "plan": f"{slug}/v{version}",
            "files": list(FILES), "hashes": file_hashes(target)}


# --------------------------------------------------------------------------
# plan check

def check(ctx, factory: str, slug: str, version: int, request: str) -> dict:
    folder = frozen_dir(ctx.root, factory, slug, version)
    records.check_id(request, "request id")
    req_path = Path(ctx.root) / "requests" / f"{request}.md"
    if not req_path.is_file():
        raise NotFound(f"no request {request}")
    req, _ = records.read(req_path)
    if req.get("for") != "plan":
        raise Refused(f"request {request} is not for a plan (for: {req.get('for')!r})")
    if req.get("factory") not in (None, factory):
        raise Refused(f"request {request} is for factory {req.get('factory')!r}, not {factory!r}")
    if req.get("plan") not in (None, f"{slug}/v{version}"):
        raise Refused(f"request {request} is for plan {req.get('plan')!r}, not {slug}/v{version}")
    if not folder.is_dir():
        raise NotFound(f"no frozen v{version}/ for plan {slug} in factory {factory}")

    asked = {}
    for h in req.get("hashes") or []:
        if isinstance(h, dict) and h.get("effect") in HASHED.values():
            asked[h["effect"]] = h.get("hash")
    now = file_hashes(folder)
    changed = []
    for entry, name in zip(now, HASHED):
        want = asked.get(entry["effect"])
        if want is None:
            changed.append({"file": name, "problem": "the request has no hash for it"})
        elif want != entry["hash"]:
            changed.append({"file": name, "problem": "changed since the request", "asked": want,
                            "now": entry["hash"]})
    if changed:
        err = CheckFailed(f"{', '.join(c['file'] for c in changed)} in v{version}/ doesn't match "
                          f"request {request}: the approval is void; ask again with fresh hashes")
        err.result = {"matches": False, "changed": changed, "hashes": now}
        raise err
    return {"matches": True, "plan": f"{slug}/v{version}", "request": request, "hashes": now}


# --------------------------------------------------------------------------
# CLI

def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("plan needs a subcommand: freeze, check")
    sub, rest = argv[0], argv[1:]
    if sub == "freeze":
        p = records._parser("plan freeze")
        p.add_argument("--factory", required=True)
        p.add_argument("--slug", required=True)
        p.add_argument("--lead-number", type=int)
        a = records._parse(p, rest)
        return freeze(ctx, a.factory, a.slug, a.lead_number)
    if sub == "check":
        p = records._parser("plan check")
        p.add_argument("--factory", required=True)
        p.add_argument("--slug", required=True)
        p.add_argument("--version", type=int, required=True)
        p.add_argument("--request", required=True)
        a = records._parse(p, rest)
        return check(ctx, a.factory, a.slug, a.version, a.request)
    raise UsageError(f"unknown subcommand: plan {sub}")
