"""The first other_model adapter (other-model v1, T3: acceptance checks 1 for the manifest, 4 and 6).

Every test replaces the adapter's TRANSPORT with a fake HTTP layer, and the network itself is shut off
for the whole module (urlopen and socket connections raise), so nothing here can reach the network.
No key exists anywhere in these tests: the adapter never reads one.
"""

from __future__ import annotations

import importlib.util
import json
import re
import socket
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from nslib import OutsideFailure, UsageError, records

jsonschema = pytest.importorskip("jsonschema")
referencing = pytest.importorskip("referencing")

CORE = Path(__file__).resolve().parents[3]
ADAPTER_DIR = CORE / "adapters" / "other_model" / "openai"
MODEL = "example-model-1"
PROMPT = "Review this diff for correctness bugs only.\n\n--- a/app/x.py\n+++ b/app/x.py\n@@\n-a = 1\n+a = 2\n"


def load():
    spec = importlib.util.spec_from_file_location("t3_other_model_adapter", ADAPTER_DIR / "adapter.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any real outside call fails the test."""
    def refuse(*a, **k):
        raise AssertionError("a test tried to reach the network")
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)


class FakeHttp:
    """Records each call and answers with the given (status, headers, body)."""

    def __init__(self, status=200, headers=None, body=None):
        self.answer = (status, headers or {"x-request-id": "req_example_1"},
                       body if body is not None else json.dumps({
                           "id": "chatcmpl-example-1",
                           "choices": [{"index": 0, "message": {"role": "assistant", "content": "1. none found"}}],
                       }).encode())
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append({"url": url, "headers": dict(headers), "body": body, "timeout": timeout})
        return self.answer


@pytest.fixture
def adapter():
    return load()


def send(adapter, fake, prompt=PROMPT, options=None):
    adapter.TRANSPORT = fake
    return adapter.request(prompt, {"adapter": "openai", "model": MODEL} if options is None else options)


# --------------------------------------------------------------------------
# The manifest (acceptance check 1)


def manifest():
    return records.parse_yaml((ADAPTER_DIR / "adapter.yaml").read_text())


def test_the_manifest_validates_against_its_schema():
    schemas = [json.loads(p.read_text()) for p in (CORE / "schemas").rglob("*.schema.json")]
    registry = referencing.Registry().with_resources(
        [(s["$id"], referencing.Resource.from_contents(s)) for s in schemas])
    schema = json.loads((CORE / "schemas" / "adapters" / "other-model.schema.json").read_text())
    jsonschema.Draft202012Validator(schema, registry=registry).validate(manifest())


def test_the_manifest_declares_a_network_secret_a_cap_and_the_api():
    m = manifest()
    assert m["role"] == "other_model" and m["operations"] == ["request"]
    caps = m["capabilities"]
    assert caps["key_as_network_secret"] is True and caps["spending_cap"] is True and caps["reached_via"] == "api"
    assert re.fullmatch(r"[a-z0-9.-]+", caps["api_host"])
    assert {s["id"] for s in m["setup"]} == {"other-model-key-secret", "other-model-spending-cap", "other-model-model"}


# --------------------------------------------------------------------------
# One request to api_host, with the model from options (acceptance check 4)


def test_one_request_to_api_host_with_the_prompt_exactly_as_given(adapter):
    fake = FakeHttp()
    out = send(adapter, fake)
    assert out == {"answer": "1. none found", "request_id": "chatcmpl-example-1", "status": 200}
    (call,) = fake.calls
    assert call["url"] == f"https://{manifest()['capabilities']['api_host']}{adapter.PATH}"
    body = json.loads(call["body"])
    assert body == {"model": MODEL, "messages": [{"role": "user", "content": PROMPT}]}
    assert body["messages"][0]["content"].encode() == PROMPT.encode()  # byte for byte


def test_the_model_comes_from_the_options(adapter):
    fake = FakeHttp()
    send(adapter, fake, options={"model": "another-example-model"})
    assert json.loads(fake.calls[0]["body"])["model"] == "another-example-model"
    with pytest.raises(UsageError, match="need a model"):
        send(adapter, FakeHttp(), options={"adapter": "openai"})
    assert not re.search(r"""^\s*MODEL\s*=|["']gpt-""", (ADAPTER_DIR / "adapter.py").read_text(), re.M)


def test_the_timeout_comes_from_the_options(adapter):
    fake = FakeHttp()
    send(adapter, fake, options={"model": MODEL, "timeout": 30})
    assert fake.calls[0]["timeout"] == 30
    for bad in (0, -1, "30", True):
        with pytest.raises(UsageError):
            send(adapter, FakeHttp(), options={"model": MODEL, "timeout": bad})


def test_the_request_id_falls_back_to_the_header(adapter):
    fake = FakeHttp(body=json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode())
    assert send(adapter, fake)["request_id"] == "req_example_1"


# --------------------------------------------------------------------------
# No key anywhere


def test_the_only_headers_it_sets_carry_no_key(adapter):
    fake = FakeHttp()
    send(adapter, fake)
    headers = {k.lower() for k in fake.calls[0]["headers"]}
    assert headers == {"content-type", "accept"}
    assert not any(re.search(r"key|auth|token|bearer|secret", h) for h in headers)


@pytest.mark.parametrize("option", ["api_key", "key", "token", "Authorization", "secret", "bearer"])
def test_an_option_that_looks_like_a_key_is_refused_and_nothing_is_sent(adapter, option):
    fake = FakeHttp()
    with pytest.raises(UsageError, match="network secret"):
        send(adapter, fake, options={"model": MODEL, option: "made-up"})
    assert fake.calls == []


def test_no_key_in_the_adapter_code_or_files():
    text = "\n".join(p.read_text() for p in ADAPTER_DIR.iterdir() if p.is_file() and p.suffix in (".py", ".yaml"))
    assert "Authorization" not in text  # no header named for a key
    assert not re.search(r"\bsk-[A-Za-z0-9_-]{16,}", text)  # nothing shaped like a key
    assert "os.environ" not in text and "getenv" not in text  # it never looks for a key
    assert sorted(p.name for p in ADAPTER_DIR.iterdir() if p.is_file()) == ["adapter.py", "adapter.yaml"]


def test_unknown_options_and_empty_prompts_send_nothing(adapter):
    fake = FakeHttp()
    with pytest.raises(UsageError, match="unknown options"):
        send(adapter, fake, options={"model": MODEL, "temperature": 0})
    with pytest.raises(UsageError, match="empty"):
        send(adapter, fake, prompt="  ")
    with pytest.raises(UsageError, match="mapping"):
        send(adapter, fake, options=["model"])
    assert fake.calls == []


# --------------------------------------------------------------------------
# Failures: typed, never retried, never echoing the prompt or the provider's text


@pytest.mark.parametrize("status, kind", [(401, "auth"), (403, "auth"), (429, "rate"), (500, "down"),
                                          (503, "down"), (404, "down"), (0, "down")])
def test_failures_are_typed_and_not_retried(adapter, status, kind):
    fake = FakeHttp(status=status, body=json.dumps({"error": {"message": "made-up provider text"}}).encode())
    with pytest.raises(OutsideFailure) as exc:
        send(adapter, fake)
    message = str(exc.value)
    assert message.startswith(f"{kind}: ")
    assert "made-up provider text" not in message and PROMPT not in message
    assert len(fake.calls) == 1


@pytest.mark.parametrize("body", [b"not json", b"{}", json.dumps({"choices": []}).encode(),
                                  json.dumps({"choices": [{"message": {"content": None}}]}).encode()])
def test_an_answer_without_text_is_down(adapter, body):
    with pytest.raises(OutsideFailure, match="^down: "):
        send(adapter, FakeHttp(body=body))


def test_the_default_transport_is_shut_off_in_tests(adapter):
    """Without a fake, the real transport is used, and the autouse guard stops it before any socket opens."""
    adapter.TRANSPORT = None
    with pytest.raises(AssertionError, match="reach the network"):
        adapter.request(PROMPT, {"model": MODEL})


# --------------------------------------------------------------------------
# Generic (acceptance check 6): the provider's name stays inside its adapter folder


def test_the_provider_name_appears_only_inside_its_adapter_folder():
    name = re.compile(r"openai", re.I)
    skip = {ADAPTER_DIR, Path(__file__).resolve().parent}
    found = []
    for path in list((CORE / "skill").rglob("*")) + list((CORE / "schemas").rglob("*")) + \
            list((CORE / "docs").rglob("*")) + list((CORE / "registry").rglob("*")):
        if path.is_file() and path.suffix in (".py", ".md", ".json", ".yaml") and not any(
                s in path.parents for s in skip):
            if name.search(path.read_text(errors="ignore")):
                found.append(str(path.relative_to(CORE)))
    assert found == []


# --------------------------------------------------------------------------
# Redirects (other-model T2): a call is strictly one request to the approved api_host


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_is_refused_not_followed(adapter, status):
    fake = FakeHttp(status=status, headers={"Location": "https://elsewhere.example/v1/chat/completions"}, body=b"")
    with pytest.raises(OutsideFailure, match=rf"^down: HTTP {status} redirect"):
        send(adapter, fake)
    assert len(fake.calls) == 1 and fake.calls[0]["url"].startswith(f"https://{adapter.api_host()}/")


def test_the_real_transport_never_follows_a_redirect(adapter, monkeypatch):
    """The opener's redirect handler answers None, so urllib raises the 3xx instead of a second request."""
    handler = next(h for h in adapter.OPENER.handlers if isinstance(h, urllib.request.HTTPRedirectHandler))
    assert isinstance(handler, adapter._NoRedirect)
    req = urllib.request.Request(f"https://{adapter.api_host()}/v1/chat/completions", data=b"{}", method="POST")
    assert handler.redirect_request(req, None, 307, "Temporary Redirect", {}, "https://elsewhere.example/") is None
    calls = []

    def fake_open(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 302, "Found", {"Location": "https://elsewhere.example/"}, None)
    monkeypatch.setattr(adapter.OPENER, "open", fake_open)
    status, _, _ = adapter._urllib(req.full_url, {}, b"{}", 5)
    assert status == 302 and calls == [req.full_url]
