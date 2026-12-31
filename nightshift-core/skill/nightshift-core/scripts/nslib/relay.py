"""ns.py relay health|keys: read the relay's routes for agents (S13; docs/adapters.md, "relay").

Each call presents the caller's route token, read from the environment by its secret name,
``RELAY_<ROUTE>_TOKEN`` (the name the route table gives the route, ``${RELAY_KEYS_TOKEN}``), and never
printed or stored. The relay's address and the routes it serves come from nightshift.yaml's
``relay`` block. The only thing written is the relay line of status/tools.json (``state``,
``response_ms``, ``checked_at``), and only when the orchestrator runs it; ``status rebuild`` keeps it.
Any other role gets the same result and exit code, with nothing written.

- an answer: ``up``;
- no answer, a timeout, a 5xx or an answer that isn't the relay's JSON: ``down``, exit 6;
- the token refused, or no token to present: ``unknown``, exit 3 (no token: nothing is called);
- a redirect: ``unknown``, exit 3. It is never followed, so the route token goes only to the relay's own
  address; the refusal names the status, never the address or the token.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import OutsideFailure, NotFound, Refused, UsageError, records
from . import effective as eff

BUILT = ("health", "keys", "uptime")
RESERVED = ("status", "deploys", "logs", "rollback", "promote")  # the host routes (S15): built, and served by a relay with a host
LOOPBACK = ("127.0.0.1", "localhost", "::1")  # the local relay of the tests is served over http here
TIMEOUT_S = 10


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Follows no redirect: a 3xx comes back as the answer, so the token never goes to another address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def token_name(route: str) -> str:
    """The secret name a route's token is read by: RELAY_<ROUTE>_TOKEN."""
    return f"RELAY_{route.upper()}_TOKEN"


def block(root) -> dict:
    """nightshift.yaml's relay block. Exit 4 when there is none (the relay isn't set up)."""
    ns = eff.read_yaml_if(Path(root) / "nightshift.yaml") or {}
    relay = ns.get("relay")
    if not isinstance(relay, dict) or not relay.get("url"):
        raise NotFound("nightshift.yaml has no relay block: the relay isn't set up")
    return relay


def _base(url: str) -> tuple[str, bool]:
    """(the address without a trailing slash, whether it is a loopback address). https only, but for loopback."""
    parts = urllib.parse.urlsplit(str(url))
    loopback = parts.hostname in LOOPBACK
    if parts.scheme != "https" and not (parts.scheme == "http" and loopback):
        raise Refused(f"the relay's url must be https, not {parts.scheme or 'none'}")
    return str(url).rstrip("/"), loopback


def _line(ctx, state: str, response_ms: int | None) -> dict:
    """The relay line, written to status/tools.json (keeping the rest of the file) only when the
    orchestrator runs the command: formats.md makes it that file's one writer."""
    line = {"state": state, "checked_at": records.now_iso(ctx)}
    if response_ms is not None:
        line["response_ms"] = response_ms
    if records.role_kind(ctx.root, ctx.role) == "orchestrator":
        path = Path(ctx.root) / "status" / "tools.json"
        data = records.read_json(path, {}) or {}
        data.setdefault("tools", [])
        data["relay"] = line
        records.write_json_if_changed(path, {k: v for k, v in data.items() if k not in ("skill", "written_at")}, ctx)
    return line


def call(ctx, route: str, query: str = "") -> dict:
    """GET one agent route with the caller's token. Returns the relay's answer; writes the relay line."""
    records.need_role(ctx)
    relay = block(ctx.root)
    if route not in (relay.get("routes") or []):
        raise Refused(f"nightshift.yaml's relay block lists no {route} route")
    base, loopback = _base(relay["url"])
    name = token_name(route)
    token = os.environ.get(name)
    if not token:
        _line(ctx, "unknown", None)
        raise Refused(f"no route token to present: {name} isn't set in this environment")
    req = urllib.request.Request(f"{base}/{route}{query}", method="GET",
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    handlers = [_NoRedirect()] + ([urllib.request.ProxyHandler({})] if loopback else [])
    opener = urllib.request.build_opener(*handlers)
    started = time.monotonic()
    status, raw = None, b""
    try:
        with opener.open(req, timeout=TIMEOUT_S) as resp:
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as err:
        status, raw = err.code, err.read()
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        _line(ctx, "down", int((time.monotonic() - started) * 1000))
        reason = getattr(err, "reason", err)
        raise OutsideFailure(f"the relay didn't answer: {type(reason).__name__}") from None
    ms = int((time.monotonic() - started) * 1000)
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        body = None
    if 300 <= status < 400:
        _line(ctx, "unknown", ms)
        raise Refused(f"the relay's {route} route answered {status}, a redirect, which isn't followed")
    if status == 401:
        _line(ctx, "unknown", ms)
        raise Refused(f"the relay refused the {route} token ({name})")
    if not isinstance(body, dict) or status >= 500 or status != 200 or body.get("ok") is not True:
        _line(ctx, "down", ms)
        raise OutsideFailure(f"the relay's {route} route answered {status}"
                             + (f": {body.get('error')}" if isinstance(body, dict) and body.get("error") else ""))
    line = _line(ctx, "up", ms)
    return {"route": route, "relay": line, "answer": {k: v for k, v in body.items() if k != "ok"}}


def health(ctx) -> dict:
    """The relay's own version, store state and key counts, and whether the version is the one recorded."""
    out = call(ctx, "health")
    answer = out.pop("answer")
    expected = str(block(ctx.root).get("version") or "")
    return {**out, "version": answer.get("version"), "store": answer.get("store"), "keys": answer.get("keys"),
            "expected_version": expected or None, "version_matches": str(answer.get("version")) == expected}


def keys(ctx, only_open: bool = False) -> dict:
    """Open keys and keys closed in the last 7 days (or open ones only), with their events."""
    out = call(ctx, "keys", "?open=1" if only_open else "")
    answer = out.pop("answer")
    return {**out, "keys": answer.get("keys") or [], "events": answer.get("events") or []}


def cli(argv, ctx) -> dict:
    """``relay health``, ``relay keys [--open]``."""
    sub = argv[0] if argv else ""
    if sub == "health":
        p = records._parser("relay health")
        records._parse(p, argv[1:])
        return health(ctx)
    if sub == "keys":
        p = records._parser("relay keys")
        p.add_argument("--open", action="store_true")
        a = records._parse(p, argv[1:])
        return keys(ctx, a.open)
    raise UsageError("relay needs a subcommand: health, keys")
