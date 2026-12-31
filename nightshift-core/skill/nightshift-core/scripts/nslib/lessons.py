"""Lessons (S10): ``lesson add`` writes one new file per lesson to ``lessons/inbox/``.

A lesson is never a rule. The steward drafts doc edits from lessons
(``lessons draft``), and only the owner's accept changes a doc
(``lessons answer`` and ``lessons apply``); those come with learning T3 and T5.

Writers: a lead (for its own factory), the orchestrator or the steward.
Workers send theirs to their lead in a report and subagents return theirs to
their parent, so ``lesson add`` refuses workers, reviewers and every other kind.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import NotEnabled, Refused, UsageError, ids, records

WRITER_KINDS = ("lead", "orchestrator", "steward")


def _ref_patterns() -> dict:
    """{origin kind: ref pattern}, read from schemas/records/lesson.json so the schema stays the one source."""
    sch = records.schema("lesson")
    common = records.schema("common")["$defs"]
    out = {}
    for rule in sch["properties"]["origin"]["allOf"]:
        when = rule["if"]["properties"]["kind"]
        ref = rule["then"]["properties"]["ref"]
        if "$ref" in ref:
            ref = common[ref["$ref"].rpartition("/")[2]]
        for kind in when.get("enum") or [when["const"]]:
            out[kind] = ref["pattern"]
    return out


def origin_kinds() -> list:
    return list(records.schema("lesson")["properties"]["origin"]["properties"]["kind"]["enum"])


def check_origin(origin) -> dict:
    """The origin as {kind, ref}. Exit 3 without one; 2 for an unknown kind or a ref of the wrong form."""
    if origin in (None, "", {}):
        raise Refused("a lesson needs an origin: what it was learned from (docs/formats.md, Learning)")
    if not isinstance(origin, dict) or set(origin) - {"kind", "ref"}:
        raise UsageError("origin is {kind, ref} and nothing else")
    kind, ref = origin.get("kind"), origin.get("ref")
    if kind not in origin_kinds():
        raise UsageError(f"origin kind {kind!r} isn't one of {', '.join(origin_kinds())}")
    if not isinstance(ref, str) or not ref:
        raise Refused(f"a {kind} origin needs its ref")
    if not re.match(_ref_patterns()[kind], ref):
        raise UsageError(f"{ref!r} isn't the form of a {kind} origin's ref (docs/formats.md, Learning)")
    return {"kind": kind, "ref": ref}


def origin_untrusted(root, origin) -> bool:
    """Whether the origin is itself untrusted: a record it names (a ledger event, a run) that says
    ``trust: untrusted``. An origin that can't be found here is left to ``lessons draft``, which drops it."""
    ref = origin["ref"]
    if not ids.is_id(ref):
        return False
    path = records.find_by_id(root, ref)
    if path is None:
        return False
    fields, _ = records.read(path)
    return fields.get("trust") == "untrusted"


def _writer(ctx, factory):
    records.need_role(ctx)
    kind = records.role_kind(ctx.root, ctx.role)
    if kind not in WRITER_KINDS:
        raise Refused(f"{ctx.role} ({kind or 'no kind'}) can't write a lesson: workers send theirs to "
                      "their lead in a report, reviewers in their findings; a lead, the orchestrator "
                      "or the steward writes it")
    if kind == "lead":
        agent = records.find_agent(ctx.root, ctx.role) or {}
        if factory is None or agent.get("factory") != factory:
            raise Refused(f"{ctx.role} writes lessons of its own factory {agent.get('factory')!r} only")


def add(ctx, fields: dict, body: str = "") -> dict:
    """Write one new lesson file. Returns {id, path}."""
    fields = {k: v for k, v in fields.items() if k not in ("skill", "written_at", "role", "run", "id")}
    if "factory" not in fields:
        raise UsageError("a lesson names its factory, or factory: null for a project-wide lesson")
    factory = fields["factory"]
    if factory is not None:
        records.check_name(factory, "factory")
    _writer(ctx, factory)
    fields["origin"] = check_origin(fields.get("origin"))
    if fields.get("trust") == "trusted" and origin_untrusted(ctx.root, fields["origin"]):
        raise Refused(f"origin {fields['origin']['ref']} is untrusted, so the lesson is too: write trust: untrusted")
    for _ in range(ids.NEW_ID_TRIES):
        rid = ids.new_id(ctx.role, now=ctx.now)
        data = records.stamp(fields, ctx, rid)
        missing = records.missing_fields("lesson", data)
        invalid = records.bad_values("lesson", data)
        if missing or invalid:
            parts = ([f"misses {', '.join(missing)}"] if missing else []) + (
                [f"has values the schema doesn't allow: {'; '.join(invalid)}"] if invalid else [])
            raise UsageError("lesson " + " and ".join(parts))
        path = Path(ctx.root) / "lessons" / "inbox" / f"{rid}.md"
        try:
            ids.write_new(path, records.join_front_matter(data, body))
            return {"id": rid, "path": records.rel(ctx, path)}
        except FileExistsError:
            continue
    raise Refused(f"no free id for {ctx.role} in lessons/inbox/")


def cli(argv, ctx) -> dict:
    """``lesson add --from FILE``."""
    if not argv or argv[0] != "add":
        raise UsageError("lesson needs a subcommand: add")
    p = records._parser("lesson add")
    p.add_argument("--from", dest="from_path", required=True)
    a = records._parse(p, argv[1:])
    fields, body = records.load_input(a.from_path, [])
    return add(ctx, fields, body)


def lessons_cli(argv, ctx) -> dict:
    """``lessons draft | answer | apply`` come with learning T3 and T5."""
    sub = argv[0] if argv else ""
    if sub in ("draft", "answer", "apply"):
        raise NotEnabled(f"lessons {sub} isn't built yet (learning T3, T5)")
    raise UsageError("lessons needs a subcommand: draft, answer, apply")
