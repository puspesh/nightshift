"""Short numbers the owner types: R- (requests and to-dos), L- (doc edits), P- (releases).

A number is given once, in a ledger event, and never reused: R- and L-numbers
in an ``asked`` event, P-numbers in a ``numbered`` event for a done effect.
Nothing is cached: every call rebuilds the map from the ledger, so an
orchestrator that lost its context (a compaction, a replacement) can never
hand out a number twice or forget one.

Who gives which (docs/formats.md, "Written by"): the orchestrator gives
R-numbers when it raises a request, and P-numbers to done releases; the
steward gives L-numbers when it saves a doc edit draft (learning plan D1).
Each writer gives only its own kind.
"""

from __future__ import annotations

import re

from pathlib import Path

from . import CheckFailed, NotFound, Refused, UsageError, ledger, records

NUMBER_RE = re.compile(r"^(?P<kind>[RLP])-(?P<n>[1-9][0-9]*)$")
KINDS = ("R", "L", "P")
DONE_KINDS = ("done", "done-by-owner")


def scan(root):
    """(numbers, next, problems) from the ledger's asked and numbered events.

    numbers: {"R-1": {"for", "hash", "event"}}, where ``for`` is the request id (the
    effect id for a P-number); next: {"R": 2, "L": 1, "P": 1};
    problems: a number given twice, or one request or effect given two numbers of a kind.
    """
    numbers, problems = {}, []
    by_request = {}
    top = {k: 0 for k in KINDS}
    for e in ledger.events(root, kind=("asked", "numbered")):
        num = str(e.get("number", ""))
        m = NUMBER_RE.match(num)
        if not m:
            problems.append({"event": e.get("id"), "problem": f"bad number {num!r}"})
            continue
        top[m["kind"]] = max(top[m["kind"]], int(m["n"]))
        target = e.get("effect_id") if e.get("kind") == "numbered" else e.get("request")
        entry = {"for": target, "hash": e.get("hash"), "event": e.get("id")}
        if num in numbers:
            problems.append({"number": num, "events": [numbers[num]["event"], e.get("id")],
                             "problem": "number given twice"})
            continue
        numbers[num] = entry
        key = (m["kind"], target)
        if key in by_request:
            problems.append({"request": target, "numbers": [by_request[key], num],
                             "problem": "request numbered twice"})
        else:
            by_request[key] = num
    return numbers, {k: top[k] + 1 for k in KINDS}, problems


def number_of(root, request_id, kind="R"):
    """The number a request was given, or None."""
    numbers, _, _ = scan(root)
    for num, entry in numbers.items():
        if entry["for"] == request_id and num.startswith(kind + "-"):
            return num
    return None


def _orchestrator(ctx, kind="R"):
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "orchestrator":
        raise Refused(f"only the orchestrator gives out {kind}-numbers"
                      + (" (the steward gives L-numbers)" if kind == "R" else ""))


def _steward(ctx):
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "steward":
        raise Refused("only the steward gives out L-numbers, when it saves a doc edit draft")


def doc_edit_path(root, edit_id):
    """lessons/<yyyy-mm>/<id>.md of a doc edit, or None (the inbox holds lessons, not edits)."""
    for p in sorted((Path(root) / "lessons").glob(f"*/{edit_id}.md")):
        if p.parent.name != "inbox":
            return p
    return None


def give(ctx, kind, for_id, hash, card=None):
    """Write the asked event for the next free number. Returns (number, event id).

    P-numbers go through ``give_release``: they number a done effect, not a request.
    """
    if kind not in KINDS:
        raise UsageError(f"number kinds are {', '.join(KINDS)}")
    if kind == "P":
        return give_release(ctx, for_id)
    if kind == "L":
        return give_lesson(ctx, for_id, hash)
    _orchestrator(ctx)
    if hash is None:
        raise UsageError(f"number give {kind} needs --hash")
    records.check_id(for_id, "request")
    path = ctx.root / "requests" / f"{for_id}.md"
    if not path.is_file():
        raise NotFound(f"no request {for_id}")
    numbers, nxt, _ = scan(ctx.root)
    for num, entry in numbers.items():
        if entry["for"] == for_id and num.startswith(kind + "-"):
            raise Refused(f"{for_id} already has {num}")
    req, _ = records.read(path)
    number = f"{kind}-{nxt[kind]}"
    source = {"kind": "card", "id": card} if card else {"kind": "file", "id": records.rel(ctx, path)}
    fields = {"number": number, "request": for_id}
    if card:
        fields["card"] = card
    if req.get("short"):
        fields["short"] = req["short"]
    eid, _ = ledger.append(ctx, "asked", factory=req.get("factory"), source=source, hash=hash, fields=fields)
    return number, eid


def give_lesson(ctx, edit_id, hash):
    """Write the ``asked`` event giving a doc edit the next free L-number. Returns (number, event id).

    Steward only. ``hash`` is the doc edit's hash. Exit 3 for another role or if the edit
    already has an L-number, 4 if there is no such doc edit.
    """
    _steward(ctx)
    if hash is None:
        raise UsageError("number give L needs --hash")
    records.check_id(edit_id, "doc edit")
    path = doc_edit_path(ctx.root, edit_id)
    if path is None:
        raise NotFound(f"no doc edit {edit_id} under lessons/<yyyy-mm>/")
    numbers, nxt, _ = scan(ctx.root)
    for num, entry in numbers.items():
        if entry["for"] == edit_id and num.startswith("L-"):
            raise Refused(f"{edit_id} already has {num}")
    edit, _ = records.read(path)
    number = f"L-{nxt['L']}"
    eid, _ = ledger.append(ctx, "asked", factory=edit.get("factory"),
                           source={"kind": "file", "id": records.rel(ctx, path)}, hash=hash,
                           fields={"number": number, "request": edit_id})
    return number, eid


def give_release(ctx, effect_id):
    """Write the ``numbered`` event giving a done effect (a release) the next free P-number.

    It cites the effect's done or done-by-owner event and carries that event's hash.
    Returns (number, event id). Exit 3 if the effect has a P-number or isn't done, 4 if
    there is no such effect.
    """
    from . import effects  # here, not at the top: effects is a large module numbers doesn't otherwise need
    _orchestrator(ctx, "P")
    records.check_id(effect_id, "effect")
    state = effects.effect_state(ctx.root, effect_id)
    result = state["result"]
    if result is None or result.get("kind") not in DONE_KINDS:
        raise Refused(f"effect {effect_id} isn't done, so it isn't a release")
    numbers, nxt, _ = scan(ctx.root)
    for num, entry in numbers.items():
        if entry["for"] == effect_id and num.startswith("P-"):
            raise Refused(f"{effect_id} already has {num}")
    number = f"P-{nxt['P']}"
    eid, _ = ledger.append(ctx, "numbered", factory=state["intent"].get("factory"),
                           source={"kind": "ledger", "id": result["id"]}, hash=result["hash"],
                           fields={"number": number, "effect_id": effect_id})
    return number, eid


def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("number needs a subcommand: give, find, rebuild")
    sub, rest = argv[0], argv[1:]
    if sub == "give":
        p = records._parser("number give")
        p.add_argument("kind")
        p.add_argument("--for", dest="for_id", required=True)
        p.add_argument("--hash")
        p.add_argument("--card")
        a = records._parse(p, rest)
        number, eid = give(ctx, a.kind, a.for_id, a.hash, a.card)
        return {"number": number, "event": eid}
    if sub == "find":
        if len(rest) != 1 or not NUMBER_RE.match(rest[0]):
            raise UsageError("number find needs one number such as R-12")
        numbers, _, _ = scan(ctx.root)
        if rest[0] not in numbers:
            raise NotFound(f"{rest[0]} was never given")
        return dict(numbers[rest[0]])
    if sub == "rebuild":
        if rest:
            raise UsageError("number rebuild takes no arguments")
        numbers, nxt, problems = scan(ctx.root)
        result = {"numbers": numbers, "next": nxt}
        if problems:
            err = CheckFailed(f"{len(problems)} problem(s) in the ledger's numbers")
            err.result = {**result, "problems": problems}
            raise err
        return result
    raise UsageError(f"unknown subcommand: number {sub}")
