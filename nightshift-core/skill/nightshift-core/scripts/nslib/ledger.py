"""The ledger: one file per event under ledger/<yyyy-mm>/, never edited.

Every approval, answer, number, change, hand-off and effect step is an
event file. Nothing else is the record of what happened: numbers, waiting
lists and effect states are all rebuilt from these files.

Library (used by effects.py, numbers.py, status.py and others):
- append(ctx, kind, *, factory, source, hash, fields, body="") -> (id, path)
  Writes any kind; writer rules are the CLI's job, so effects.py can write
  effect steps. For an ``intent`` with no effect_id, effect_id is the new id.
- events(root, *, kind=None, factory=None, effect=None, request=None, since=None)
  Every event as its front matter plus ``path``, oldest first (by written_at;
  within one second, by file time, then id).
- policy_hash(root, factory): the policy in force, from nslib.effective.

CLI: ``ledger append`` and ``ledger list`` (docs/cli.md).
"""

from __future__ import annotations

import argparse
import re
from datetime import timezone
from pathlib import Path

from . import NotEnabled, NotFound, Refused, UsageError, hashing, ids, records

# Writer rules (docs/formats.md, "Written by"); the kinds themselves come from the schema.
ORCHESTRATOR_ONLY = ("approval", "answer", "change", "hand-off", "withdrawn", "expired")
# The owner's word is checkable only from where it was given (docs/formats.md).
OWNER_SOURCES = {"approval": ("tap", "card", "message", "pr"), "answer": ("card", "message")}
NEEDS_REQUEST = ("approval", "answer", "withdrawn", "expired")


def kinds() -> list:
    """Every ledger kind, from schemas/records/ledger-event.json, so a new kind needs no code."""
    return list(records.schema("ledger-event")["properties"]["kind"]["enum"])


def effect_kinds() -> list:
    """Kinds that are effect steps: the schema requires effect_id for them."""
    return [k for k in kinds() if "effect_id" in records.missing_fields("ledger-event", {"kind": k})]
SOURCE_KINDS = ("card", "tap", "message", "pr", "ledger", "schedule", "file", "relay", "url")


def _check_option(kind, source, fields):
    """An approval or answer from a card (a ``tap`` or ``card`` source) carries ``option``, the tapped
    option's label word for word (the steward checks it); a message or pr source carries none."""
    kind_of = parse_source(source)["kind"] if source is not None else None
    card = kind_of in ("card", "tap")
    option = fields.get("option")
    if card and not (isinstance(option, str) and option.strip()):
        raise UsageError(f"an {kind} with a {kind_of} source needs --set option=<the tapped option's label>")
    if not card and "option" in fields:
        raise UsageError(f"option is only for a card source or a tap: this {kind} cites {source!r}")


RULE_APPROVER = re.compile(r"^AR-[1-9][0-9]*$")


def _under_rule(ctx, kind, fields, source, factory):
    """An approval under a rule (docs/formats.md, "Approval rules"). Refuses (exit 3) ``approved_by: AR-n``
    on anything but the orchestrator's plan approval under a rule in force now, whose ``conditions`` list
    every condition ``rule check`` evaluates, each passed, as rule check finds them again now. Sets
    ``sampled``: true on the Nth, 2Nth, ... approval under the rule, in ledger order. ``conditions`` and
    ``sampled`` are refused on any other event."""
    by = fields.get("approved_by")
    if not (isinstance(by, str) and RULE_APPROVER.match(by)):
        extra = [k for k in ("conditions", "sampled") if k in fields]
        if extra:
            raise Refused(f"{', '.join(extra)} appear only on an approval under a rule (approved_by: AR-<n>)")
        return source
    if kind != "approval":
        raise Refused(f"approved_by {by} is for an approval of a plan under a rule, not a {kind} event")
    if fields.get("for") != "plan":
        raise Refused(f"a rule approves plans only: approved_by {by} with for: {fields.get('for')!r}")
    if "sampled" in fields:
        raise Refused("sampled is set by ledger append from the rule's sample, never given")
    want = f"file:rules/{by}.md"
    if source is not None and parse_source(source) != parse_source(want):
        raise Refused(f"an approval under {by} cites the rule file ({want}), not {source!r}")
    from . import CheckFailed, rules
    try:
        found = rules.check(ctx, by, fields.get("request"))
    except CheckFailed as exc:
        raise Refused(f"rule check fails now, so {by} can't approve it: {exc}") from None
    req = records.read(Path(ctx.root) / "requests" / f"{fields['request']}.md")[0]
    if factory != req.get("factory"):
        raise Refused(f"the approval's factory {factory!r} isn't the request's ({req.get('factory')!r})")
    given = fields.get("conditions")
    if not isinstance(given, list) or not all(isinstance(c, dict) for c in given):
        raise Refused(f"an approval under {by} lists its conditions: each name, result and evidence")
    names = [c.get("name") for c in given]
    need = [c["name"] for c in found["conditions"]]
    missing, unknown = [n for n in need if n not in names], [n for n in names if n not in need]
    failed = [c.get("name") for c in given if c.get("result") != "pass"]
    if missing or unknown or failed or len(names) != len(set(names)):
        raise Refused(f"conditions must list each of {', '.join(need)} once, each passed"
                      + (f"; missing {', '.join(missing)}" if missing else "")
                      + (f"; not {by}'s: {', '.join(map(str, unknown))}" if unknown else "")
                      + (f"; not passed: {', '.join(map(str, failed))}" if failed else ""))
    rule = rules.read_rule(ctx.root, by)[0]
    n = rule.get("sample")
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise Refused(f"{by} has no readable sample (N); nothing can be approved under it")
    before = sum(1 for e in events(ctx.root, kind="approval") if e.get("approved_by") == by)
    fields["sampled"] = (before + 1) % n == 0
    return want


def parse_source(value):
    """A source as docs/formats.md defines it, from a dict or ``<kind>:<value>``.

    ``pr:<number>@<commit>``, ``url:<address>``, else ``<kind>:<id>``.
    """
    if isinstance(value, dict):
        src = dict(value)
    elif isinstance(value, str) and ":" in value:
        kind, _, rest = value.partition(":")
        if kind == "pr":
            m = re.match(r"^(\d+)@([0-9a-f]{7,64})$", rest)
            if not m:
                raise UsageError(f"a pr source is pr:<number>@<commit>, got {value!r}")
            src = {"kind": "pr", "pr": int(m[1]), "commit": m[2]}
        elif kind == "url":
            src = {"kind": "url", "url": rest}
        else:
            src = {"kind": kind, "id": rest}
    else:
        raise UsageError(f"a source is <kind>:<id> (kinds {', '.join(SOURCE_KINDS)}), got {value!r}")
    if src.get("kind") not in SOURCE_KINDS:
        raise UsageError(f"unknown source kind {src.get('kind')!r}")
    need = {"pr": ("pr", "commit"), "url": ("url",)}.get(src["kind"], ("id",))
    for f in need:
        if not src.get(f):
            raise UsageError(f"a {src['kind']} source needs {f}")
    return src


def policy_hash(root, factory):
    """Hash of the effective rules in force (factory, or the project for None), or None if unknown."""
    try:
        from . import effective  # T6
        fn = effective.policy_hash
    except (ImportError, AttributeError):
        return None
    try:
        return fn(root, factory)
    except NotEnabled:
        return None


def month_dir(root, now) -> Path:
    return Path(root) / "ledger" / now.strftime("%Y-%m")


def append(ctx, kind, *, factory, source, hash, fields=None, body=""):
    """Write one event file. Returns (id, path). Never overwrites."""
    records.need_role(ctx)
    if kind not in kinds():
        raise UsageError(f"unknown ledger kind {kind!r}")
    fields = dict(fields or {})
    if factory is not None:
        records.check_name(factory, "factory")
    src = parse_source(source) if source is not None else None
    if src is None:
        raise UsageError("a ledger event needs a source")
    if hash is None:
        raise UsageError("a ledger event needs a hash")
    if not re.match(r"^[0-9a-f]{64}$", str(hash)):
        raise UsageError(f"not a hash: {hash!r}")
    ph = fields.pop("policy_hash", None) or policy_hash(ctx.root, factory)
    if not ph:
        raise UsageError(
            "policy hash unknown: nslib.effective can't give it here; pass policy_hash in the fields"
        )
    for _ in range(ids.NEW_ID_TRIES):
        eid = ids.new_id(ctx.role, now=ctx.now)
        head = {"kind": kind, "factory": factory, "source": src, "hash": hash, "policy_hash": ph}
        extra = {k: v for k, v in fields.items() if k not in head and k != "id"}
        if kind == "intent" and not extra.get("effect_id"):
            extra["effect_id"] = eid
        data = records.stamp({**head, **extra}, ctx, eid)
        missing = records.missing_fields("ledger-event", data)
        if missing:
            raise UsageError(f"{kind} event misses fields: {', '.join(missing)}")
        invalid = records.bad_values("ledger-event", data)
        if invalid:
            raise UsageError(f"{kind} event has values the schema doesn't allow: {'; '.join(invalid)}")
        path = month_dir(ctx.root, ctx.now) / f"{eid}.md"
        try:
            ids.write_new(path, records.join_front_matter(data, body))
            return eid, path
        except FileExistsError:
            continue
    raise Refused(f"no free id for {ctx.role} in the ledger")


def kinds_of(root, ids) -> dict:
    """id -> the kind of the ledger event with that id, or None when there is no such event."""
    out = {}
    for eid in ids:
        found = sorted(Path(root, "ledger").glob(f"*/{eid}.md")) if isinstance(eid, str) and eid else []
        out[eid] = records.read(found[0])[0].get("kind") if found else None
    return out


def events(root, *, kind=None, factory=None, effect=None, request=None, since=None):
    """All events, oldest first: front matter plus ``path`` (relative to root).

    Reads every event file (months before ``since`` are skipped). A file that
    can't be read, or has no ``kind``, stops the call with BadRecord naming it
    (exit 1): numbers and effect states can't be trusted with an event missing.
    """
    root = Path(root)
    base = root / "ledger"
    if not base.is_dir():
        return []
    since_t = records.parse_time(since) if isinstance(since, str) else since
    first_month = since_t.astimezone(timezone.utc).strftime("%Y-%m") if since_t else None
    out = []
    for p in base.glob("*/*.md"):
        if p.name.startswith(".") or (first_month and p.parent.name < first_month):
            continue
        fields, _ = records.read(p)
        if not fields.get("kind"):
            err = records.BadRecord(f"{p.relative_to(root).as_posix()}: ledger event with no kind")
            err.result = {"path": p.relative_to(root).as_posix()}
            raise err
        if kind is not None and fields.get("kind") not in ((kind,) if isinstance(kind, str) else kind):
            continue
        if factory is not None and fields.get("factory") != factory:
            continue
        if effect is not None and fields.get("effect_id") != effect:
            continue
        if request is not None and fields.get("request") != request:
            continue
        when = records.parse_time(fields["written_at"]) if fields.get("written_at") else None
        if since_t is not None and (when is None or when < since_t):
            continue
        fields["path"] = p.relative_to(root).as_posix()
        out.append((when is None, when or 0, p.stat().st_mtime_ns, str(fields.get("id")), fields))
    # Times are to the second; within one second the file written first comes first.
    out.sort(key=lambda t: t[:4])
    out = [t[4] for t in out]
    return out


def _default_hash(ctx, kind, fields):
    """What an event's hash holds when --hash isn't given (docs/formats.md, Ledger events)."""
    if kind == "answer" and fields.get("answer") is not None:
        return hashing.digest(str(fields["answer"]))
    target = {"withdrawn": "request", "expired": "request", "change": "change", "hand-off": "intake"}.get(kind)
    if target and fields.get(target):
        path = records.find_by_id(ctx.root, str(fields[target]))
        if path is None:
            raise NotFound(f"no {target} with id {fields[target]}")
        return hashing.digest_file(path)
    raise UsageError(f"{kind} needs --hash")


def _review_source(ctx, factory, fields, source):
    """A review is written by a reviewer of the factory, about one of its frozen plans (approval-rules D2).
    Its source is the frozen plan folder; another source is refused."""
    agent = records.find_agent(ctx.root, ctx.role)
    if not factory or not agent or agent.get("kind") != "reviewer" or agent.get("factory") != factory:
        raise Refused(f"only a reviewer of factory {factory!r} in status/agents.json writes a review of its plan")
    m = re.match(r"^([a-z0-9]+(?:-[a-z0-9]+)*)/v([1-9][0-9]*)$", str(fields.get("plan") or ""))
    if not m:
        raise UsageError("a review needs --set plan=<slug>/v<N>")
    folder = f"factories/{factory}/plans/{m[1]}/v{m[2]}"
    if not (Path(ctx.root) / folder).is_dir():
        raise NotFound(f"no frozen plan {folder}/")
    want = {"kind": "file", "id": folder}
    if source is not None and parse_source(source) != want:
        raise Refused(f"a review cites the frozen plan it reviewed, file:{folder}")
    return want


def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("ledger needs a subcommand: append, list")
    sub, rest = argv[0], argv[1:]
    if sub == "append":
        p = records._parser("ledger append")
        p.add_argument("kind")
        p.add_argument("--factory")
        p.add_argument("--source")
        p.add_argument("--hash")
        p.add_argument("--from", dest="from_path")
        p.add_argument("--set", action="append", default=[])
        a = records._parse(p, rest)
        if a.kind not in kinds():
            raise UsageError(f"unknown ledger kind {a.kind!r}")
        if a.kind in effect_kinds():
            raise Refused(f"{a.kind} events are written through 'effect', not 'ledger append'")
        if a.kind == "asked":
            raise Refused("asked events are written through 'number give', not 'ledger append'")
        if a.kind == "doc-applied":
            raise Refused("doc-applied events are written by 'lessons apply', run by the doc's owner, "
                          "not 'ledger append'")
        if a.kind == "rule":
            raise Refused("rule events are written by 'change apply' (added, changed, revoked; S7 T3) and "
                          "'rule suspend' (suspended), not 'ledger append': a rule is the owner's")
        records.need_role(ctx)
        if a.kind in ORCHESTRATOR_ONLY and records.role_kind(ctx.root, ctx.role) != "orchestrator":
            raise Refused(f"only the orchestrator writes {a.kind} events")
        fields, body = records.load_input(a.from_path, a.set)
        source = fields.pop("source", None) if a.source is None else a.source
        if a.kind in NEEDS_REQUEST:
            req = fields.get("request")
            records.check_id(req, "request")
            if not (Path(ctx.root) / "requests" / f"{req}.md").is_file():
                raise NotFound(f"no request {req}")
        factory = a.factory if a.factory is not None else fields.pop("factory", None)
        under_rule = bool(RULE_APPROVER.match(str(fields.get("approved_by") or "")))
        source = _under_rule(ctx, a.kind, fields, source, factory)  # under a rule: the rule file
        if not under_rule and a.kind in OWNER_SOURCES and source is not None:
            if parse_source(source)["kind"] not in OWNER_SOURCES[a.kind]:
                raise Refused(f"an {a.kind} cites a {', '.join(OWNER_SOURCES[a.kind])}, where the owner gave it")
        if a.kind in OWNER_SOURCES:
            _check_option(a.kind, source, fields)
        h = a.hash or fields.pop("hash", None) or _default_hash(ctx, a.kind, fields)
        if a.kind == "review":
            source = _review_source(ctx, factory, fields, source)
        eid, path = append(ctx, a.kind, factory=factory, source=source, hash=h, fields=fields, body=body)
        return {"id": eid, "path": records.rel(ctx, path)}
    if sub == "list":
        p = records._parser("ledger list")
        p.add_argument("--kind")
        p.add_argument("--request")
        p.add_argument("--effect")
        p.add_argument("--factory")
        p.add_argument("--since")
        a = records._parse(p, rest)
        evs = events(ctx.root, kind=a.kind, factory=a.factory, effect=a.effect,
                     request=a.request, since=a.since)
        keep = ("id", "kind", "role", "factory", "written_at", "path")
        shown = ("action", "announcement")  # an announcement event also shows what it did and to which one
        return {"events": [{**{k: e.get(k) for k in keep},
                            **({k: e.get(k) for k in shown} if e.get("kind") == "announcement" else {})}
                           for e in evs]}
    raise UsageError(f"unknown subcommand: ledger {sub}")
