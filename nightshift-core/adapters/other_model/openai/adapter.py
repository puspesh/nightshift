"""The other_model adapter for OpenAI: one chat completions request, one answer.

Interface: docs/adapters.md, "other_model". The core calls ``request`` only from
an ``other_model_request`` effect's done step (``ns.py ask-model``, docs/cli.md);
nothing else calls it. Python standard library only.

What it does, and what it never does:

- ``request(prompt, options)`` sends one HTTPS POST to the manifest's
  ``api_host`` and nothing else, with the prompt exactly as given and the model
  from ``options`` (``services.other_model`` in nightshift.yaml). There is no
  model constant.
- It never reads, holds or sends a key. The key is a network secret bound to
  ``api_host``: the platform adds it on the way out. The only headers this code
  sets are Content-Type and Accept, and an option that looks like a key is
  refused.
- It never retries and never follows a redirect: a call that spends money is one request, once. A failure raises
  ``OutsideFailure`` whose message starts with its kind (``auth``, ``rate`` or
  ``down``), which the caller reports as ``blocked: tool:<name>:<kind>``. The
  message carries the HTTP status, never the prompt or the provider's text.
- The answer is returned as data (P11). Nothing here acts on it.

Tests replace ``TRANSPORT`` with a fake HTTP layer; no test reaches the network.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from nslib import OutsideFailure, UsageError, records

HERE = Path(__file__).resolve().parent
PATH = "/v1/chat/completions"
TIMEOUT = 120  # seconds; options may set a shorter or longer one
OPTIONS = {"adapter", "model", "timeout"}
KEY_LIKE = re.compile(r"(key|token|secret|auth|password|credential|bearer)", re.I)

# Replaced in tests: TRANSPORT(url, headers, body, timeout) -> (status, response headers, body bytes).
TRANSPORT = None


def api_host() -> str:
    """The manifest's api_host: the only host this adapter ever calls."""
    man = records.parse_yaml((HERE / "adapter.yaml").read_text(encoding="utf-8")) or {}
    host = (man.get("capabilities") or {}).get("api_host")
    if not isinstance(host, str) or not re.fullmatch(r"[a-z0-9.-]+", host):
        raise UsageError("the adapter manifest has no valid api_host")
    return host


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: a call is strictly one request to the approved api_host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # urllib then raises HTTPError with the 3xx status, which request() refuses


OPENER = urllib.request.build_opener(_NoRedirect)


def _urllib(url: str, headers: dict, body: bytes, timeout: float):
    """One HTTPS POST, redirects refused. Returns (status, headers, body); status 0 means no answer."""
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with OPENER.open(req, timeout=timeout) as resp:  # https only, fixed host, no redirects
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers or {}), exc.read() if exc.fp else b""
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, {}, b""


def _kind(status: int) -> str:
    """The failure kind docs/adapters.md names: auth, rate or down."""
    if status in (401, 403):
        return "auth"
    if status == 429:
        return "rate"
    return "down"


def _check_options(options) -> dict:
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise UsageError("options must be a mapping (services.other_model in nightshift.yaml)")
    keyish = sorted(k for k in options if KEY_LIKE.search(str(k)))
    if keyish:
        raise UsageError(f"options may not carry a key ({', '.join(keyish)}): the key is a network secret "
                         "for the adapter's api_host, never an option")
    unknown = sorted(set(options) - OPTIONS)
    if unknown:
        raise UsageError(f"unknown options for this adapter: {', '.join(unknown)}")
    model = options.get("model")
    if not isinstance(model, str) or not model.strip():
        raise UsageError("options need a model (services.other_model.model in nightshift.yaml)")
    timeout = options.get("timeout", TIMEOUT)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise UsageError("options.timeout must be a positive number of seconds")
    return options


def request(prompt: str, options: dict | None = None) -> dict:
    """Send ``prompt`` exactly as given, once. Returns ``answer`` (text, as data), ``request_id`` and
    ``status``: the evidence for the effect's done event. Raises UsageError for a bad prompt or
    options (nothing sent) and OutsideFailure (auth, rate or down) when the call fails."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise UsageError("the prompt is empty")
    options = _check_options(options)
    body = {"model": options["model"], "messages": [{"role": "user", "content": prompt}]}
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    url = f"https://{api_host()}{PATH}"
    status, resp_headers, raw = (TRANSPORT or _urllib)(url, headers, json.dumps(body).encode("utf-8"),
                                                       options.get("timeout", TIMEOUT))
    if 300 <= status < 400:
        raise OutsideFailure(f"down: HTTP {status} redirect from the other model's API, not followed")
    if not 200 <= status < 300:
        raise OutsideFailure(f"{_kind(status)}: HTTP {status or 'no answer'} from the other model's API")
    try:
        data = json.loads(raw.decode("utf-8"))
        answer = data["choices"][0]["message"]["content"]
    except (ValueError, UnicodeDecodeError, KeyError, IndexError, TypeError):
        raise OutsideFailure(f"down: HTTP {status} from the other model's API without an answer") from None
    if not isinstance(answer, str):
        raise OutsideFailure(f"down: HTTP {status} from the other model's API without an answer")
    lowered = {str(k).lower(): v for k, v in (resp_headers or {}).items()}
    request_id = data.get("id") or lowered.get("x-request-id")
    return {"answer": answer, "request_id": request_id, "status": status}
