"""ask-model: one question to another company's model, as an effect (S9).

Contract: docs/cli.md, "ask-model (S9)"; the role's interface: docs/adapters.md,
"other_model". The steps run in this order, and a step that fails stops the
rest, so nothing is sent unless every earlier step passed:

1. **Grant.** The caller is the lead of RUN_ID's factory, the run is open and
   its lead number current; NAME is a ``tools`` entry for the ``other_model``
   role, granted to the caller's role. Exit 3 otherwise.
2. **Prompt.** ``secrets scan`` finds nothing in it, and it carries no marker
   or id of a ledger event, run record or checkpoint (decision D1). Exit 3.
3. **Effect steps** (decision D2). An ``other_model_request`` intent, keyed by
   the run id and the prompt's hash, under the owner's approval (``--approval``)
   or the auto action in force; then the adapter's ``request``, once, in the
   done step; then ``effect done`` with the request id and status. An adapter
   error exits 4 with ``blocked: tool:<name>:<kind>`` and leaves the intent open.
4. **Run record.** One ``other_model_calls`` entry on success and on error.
   Money may be spent by then, so a failed append never hides the answer or the
   done event: both are printed with the failure.

The answer is data (P11): this module prints it and never acts on it.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from . import NotFound, NsError, OutsideFailure, Refused, UsageError
from . import adapters as _adapters
from . import effective as _effective
from . import effects as _effects
from . import hashing, ledger, records
from . import secrets as _secrets

ROLE = "other_model"
EFFECT = "other_model_request"
KINDS = ("auth", "rate", "down")  # the adapter's failure kinds, docs/adapters.md

# Front matter lines that mark a ledger event, a run record or a checkpoint (D1).
_FIELD = r"^[ \t]*{}[ \t]*:"
MARKERS = {
    "ledger event": [_FIELD.format("effect_(?:id|key|type)"), _FIELD.format("policy_hash")],
    "run record": [_FIELD.format("ledger_events"), _FIELD.format("other_model_calls")],
    "checkpoint": [_FIELD.format("last_event"), _FIELD.format("lead_number"), _FIELD.format("verify_first")],
}
ID_TOKEN = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*-\d{8}T\d{6}Z-[a-z0-9]{4}")


class Blocked(NotFound):
    """The adapter failed: ``blocked: tool:<name>:<kind>`` (exit 4)."""


# --------------------------------------------------------------------------
# 1. Grant


def _run(ctx, run_id: str, lead_number):
    """The open run record RUN_ID of the caller's factory, and the lead number to check."""
    records.check_id(run_id, "run id")
    path = records.find_by_id(ctx.root, run_id)
    if path is None or records.kind_of(records.rel(ctx, path))[0] != "run-record":
        raise Refused(f"{run_id} is not a run record")
    data, _ = records.read(path)
    factory = data.get("factory")
    if not records._lead_of(ctx.root, ctx.role, factory):
        raise Refused(f"{ctx.role} is not the lead of factory {factory!r}: only a lead (or its subagents, "
                      "under the lead's run) asks another model")
    if data.get("result") is not None:
        raise Refused(f"run {run_id} is closed ({data['result']})")
    number = lead_number if lead_number is not None else data.get("lead_number")
    if number is None:
        raise Refused(f"run {run_id} has no lead number; give --lead-number")
    records.check_lead_number(ctx, number)
    return factory, int(number)


def _grant(rules: dict, role: str, name: str) -> dict:
    tool = (rules.get("tools") or {}).get(name)
    if not isinstance(tool, dict):
        raise Refused(f"no tool {name!r} in this factory's tools")
    if tool.get("role") != ROLE:
        raise Refused(f"tool {name!r} is for {tool.get('role') or tool.get('connector') or 'nothing'}, "
                      f"not {ROLE}")
    agents = rules.get("agents") or {}
    entry = agents.get(role) or agents.get(re.sub(r"-\d+$", "", role)) or {}
    if entry.get("kind") != "lead":
        raise Refused(f"{role} is not a lead in this factory's agents")
    granted = {str(g).split(":")[0] for g in entry.get("tools") or []}
    if name not in granted:
        raise Refused(f"tool {name!r} is not granted to {role}")
    return tool


# --------------------------------------------------------------------------
# 2. Prompt


def prompt_findings(root, text: str) -> list[str]:
    """What makes a prompt unsendable: secrets, and markers or ids of the ledger, runs or checkpoints."""
    found = [f"a secret ({f['kind']}) on line {f['line']}" for f in _secrets.scan_text(text)]
    kinds = "|".join(re.escape(k) for k in ledger.kinds())
    if re.search(_FIELD.format("kind") + rf"[ \t]*[\"']?(?:{kinds})[\"']?[ \t]*$", text, re.M):
        found.append("a ledger event's kind line")
    for what, patterns in MARKERS.items():
        hits = sorted({m.group(0).strip().rstrip(":").strip() for p in patterns for m in re.finditer(p, text, re.M)})
        if hits:
            found.append(f"a {what}'s fields ({', '.join(hits)})")
    root = Path(root)
    for rid in sorted(set(ID_TOKEN.findall(text))):
        path = records.find_by_id(root, rid)
        if path is None:
            continue
        relpath = path.relative_to(root).as_posix()
        if relpath.startswith("ledger/"):
            found.append(f"the id of ledger event {rid}")
        elif records.kind_of(relpath)[0] == "run-record":
            found.append(f"the id of run record {rid}")
    return found


# --------------------------------------------------------------------------
# 3 and 4. Effect steps and run record


def _adapter(ctx, tool: dict, factory: str):
    name = tool.get("adapter") or _adapters.name_for(ctx, ROLE, factory)
    module = _adapters.load(_adapters.find(ROLE, name))
    if not callable(getattr(module, "request", None)):
        raise Refused(f"the {ROLE} adapter {name!r} has no request operation")
    p = Path(ctx.root) / "nightshift.yaml"
    services = (records.parse_yaml(p.read_text(encoding="utf-8")) or {}).get("services") or {} if p.is_file() else {}
    options = services.get(ROLE)
    return name, module, dict(options) if isinstance(options, dict) else {}


def _kind(exc: Exception) -> str:
    head = str(exc).split(":", 1)[0].strip()
    return head if isinstance(exc, OutsideFailure) and head in KINDS else "down"


def _log(ctx, run_id, number, entry) -> str | None:
    """Append the run record entry; the failure's text if it couldn't be appended."""
    try:
        records.append_run(ctx, run_id, {"other_model_calls": [entry]}, number)
    except (NsError, OSError) as exc:
        return f"{type(exc).__name__}: {exc}"
    return None


def ask(ctx, tool_name: str, prompt: str, run_id: str, lead_number=None, approval: str | None = None) -> dict:
    records.need_role(ctx)
    # 1. Grant: the caller, its run and the tool.
    factory, number = _run(ctx, run_id, lead_number)
    rules, policy_hash = _effective.effective(ctx.root, factory)
    tool = _grant(rules, ctx.role, tool_name)
    # 2. Prompt.
    if not prompt.strip():
        raise UsageError("the prompt file is empty")
    found = prompt_findings(ctx.root, prompt)
    if found:
        err = Refused("the prompt may not be sent: it carries " + "; ".join(found))
        err.result = {"found": found}
        raise err
    adapter_name, adapter, options = _adapter(ctx, tool, factory)
    # 3. Effect steps: the intent first, refused without an approval or the auto action.
    content_hash = hashing.digest(prompt)
    it = _effects.intent(ctx, EFFECT, factory=factory, key=f"run={run_id},prompt_hash={content_hash}",
                         content_hash=content_hash, approval=approval,
                         auto=None if approval else policy_hash)
    effect = it["intent"]
    entry = {"at": records.now_iso(ctx), "tool": tool_name, "adapter": adapter_name, "sent": prompt,
             "effect": effect}
    try:
        answer = adapter.request(prompt, options)
    except Exception as exc:  # any adapter error: the intent stays open for effect recover
        kind = _kind(exc)
        logged = _log(ctx, run_id, number, {**entry, "result": f"error: {exc}"})
        err = Blocked(f"blocked: tool:{tool_name}:{kind}")
        err.result = {"blocked": f"tool:{tool_name}:{kind}", "tool": tool_name, "adapter": adapter_name,
                      "run": run_id, "effect": effect, "run_record": logged or "appended"}
        raise err from None
    text = answer.get("answer") if isinstance(answer, dict) else None
    text = text if isinstance(text, str) else ""
    evidence = {"status_code": answer.get("status") if isinstance(answer, dict) else None,
                "object_id": answer.get("request_id") if isinstance(answer, dict) else None}
    evidence = {k: v for k, v in evidence.items() if v not in (None, "")} or {"note": "no request id or status"}
    done = _effects.done(ctx, effect, evidence)
    # 4. Run record.
    out = {"answer": text, "tool": tool_name, "adapter": adapter_name, "run": run_id, "effect": effect,
           "event": done["event"]}
    logged = _log(ctx, run_id, number, {**entry, "result": text})
    if logged:
        err = Refused(f"the call was made and its done event written, but the run record entry was not "
                      f"appended: {logged}")
        err.result = {**out, "run_record": logged}
        raise err
    return out


# --------------------------------------------------------------------------
# CLI


def cli(argv: list[str], ctx) -> dict:
    p = argparse.ArgumentParser(prog="ask-model", add_help=False, exit_on_error=False)
    p.add_argument("--tool", required=True)
    p.add_argument("--prompt-file", required=True)
    p.add_argument("--run", required=True)
    p.add_argument("--lead-number", type=int)
    p.add_argument("--approval")
    try:
        a, extra = p.parse_known_args(argv)
    except (argparse.ArgumentError, SystemExit) as exc:
        raise UsageError(f"usage: ask-model --tool NAME --prompt-file F --run RUN_ID [--lead-number N] "
                         f"[--approval ID]: {exc}") from None
    if extra:
        raise UsageError(f"unknown arguments: {' '.join(extra)}")
    try:
        prompt = Path(a.prompt_file).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UsageError(f"the prompt file can't be read: {type(exc).__name__}") from None
    return ask(ctx, a.tool, prompt, a.run, a.lead_number, a.approval)
