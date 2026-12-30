"""Short numbers the owner types: R- (requests and to-dos), L- (doc edits), P- (releases).

A number is given once, in an ``asked`` ledger event, and never reused.
Nothing is cached: every call rebuilds the map from the ledger, so an
orchestrator that lost its context (a compaction, a replacement) can never
hand out a number twice or forget one.

L- and P-numbers come with stage 2; ``number give L|P`` exits 9 in the core,
but find and rebuild already read all three kinds.
"""

from __future__ import annotations

import re

from . import CheckFailed, NotEnabled, NotFound, Refused, UsageError, ledger, records

NUMBER_RE = re.compile(r"^(?P<kind>[RLP])-(?P<n>[1-9][0-9]*)$")
KINDS = ("R", "L", "P")
ENABLED = ("R",)


def scan(root):
    """(numbers, next, problems) from the ledger's asked events.

    numbers: {"R-1": {"for", "hash", "event"}}; next: {"R": 2, "L": 1, "P": 1};
    problems: a number given twice, or one request given two numbers of a kind.
    """
    numbers, problems = {}, []
    by_request = {}
    top = {k: 0 for k in KINDS}
    for e in ledger.events(root, kind="asked"):
        num = str(e.get("number", ""))
        m = NUMBER_RE.match(num)
        if not m:
            problems.append({"event": e.get("id"), "problem": f"bad number {num!r}"})
            continue
        top[m["kind"]] = max(top[m["kind"]], int(m["n"]))
        entry = {"for": e.get("request"), "hash": e.get("hash"), "event": e.get("id")}
        if num in numbers:
            problems.append({"number": num, "events": [numbers[num]["event"], e.get("id")],
                             "problem": "number given twice"})
            continue
        numbers[num] = entry
        key = (m["kind"], e.get("request"))
        if key in by_request:
            problems.append({"request": e.get("request"), "numbers": [by_request[key], num],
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


def give(ctx, kind, for_id, hash, card=None):
    """Write the asked event for the next free number. Returns (number, event id)."""
    if kind not in KINDS:
        raise UsageError(f"number kinds are {', '.join(KINDS)}")
    if kind not in ENABLED:
        raise NotEnabled(f"{kind}-numbers come with stage 2")
    records.need_role(ctx)
    if records.role_kind(ctx.root, ctx.role) != "orchestrator":
        raise Refused("only the orchestrator gives out numbers")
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


def cli(argv, ctx) -> dict:
    if not argv:
        raise UsageError("number needs a subcommand: give, find, rebuild")
    sub, rest = argv[0], argv[1:]
    if sub == "give":
        p = records._parser("number give")
        p.add_argument("kind")
        p.add_argument("--for", dest="for_id", required=True)
        p.add_argument("--hash", required=True)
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
