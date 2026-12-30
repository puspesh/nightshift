"""Find secrets, and private email addresses, in files before they are kept or pushed.

Credentials are named, never stored (spec, "Rules for every tool"): a
config file says which kind of secret a tool uses (``secret: network``),
never the value. The validator runs this over every config file, and
``ns.py secrets scan`` runs over a PR's files.

A finding gives the path, the line and the kind, never the matched text,
so the output itself can be logged or posted safely.

Kinds:
- ``private-key``: a PEM private key block.
- ``access-key``: a cloud access key id (fixed prefix and length).
- ``token``: a token with a well-known prefix, as services issue them.
- ``jwt``: a signed web token (three base64url parts).
- ``url-credentials``: a user and password inside a URL.
- ``assignment``: a field or variable named like a secret (password, pass,
  token, secret, key, ...) holding a value rather than a reference: 12
  characters or more, or 6 or more for a password.
- ``auth-header``: an Authorization header with its credentials.
- ``email-address``: a personal email address. Noreply addresses and the
  reserved example domains are allowed.

Kinds name the shape of a credential, never a vendor. The ``token`` list is
the one place in the core where vendor prefixes can't be avoided: a prefix
is what makes such a token recognisable. A new service needs a new prefix
only if its tokens have no other recognisable shape.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import CheckFailed, NotFound, UsageError

_PATTERNS = [
    ("private-key", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----")),
    ("access-key", re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[0-9A-Z]{16}\b")),
    ("token", re.compile(
        r"(?<![A-Za-z0-9_])(?:"
        r"gh[pousr]_[A-Za-z0-9]{30,}"
        r"|github_pat_[A-Za-z0-9_]{40,}"
        r"|glpat-[A-Za-z0-9_-]{20,}"
        r"|xox[abposr]-[A-Za-z0-9-]{10,}"
        r"|sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}"
        r"|AIza[0-9A-Za-z_-]{35}"
        r"|(?:sk|rk|pk)_live_[A-Za-z0-9]{16,}"
        r"|npm_[A-Za-z0-9]{36}"
        r")")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("url-credentials", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"]+:[^\s/@'\"]{3,}@[^\s/'\"]")),
]

_ASSIGN = re.compile(
    r"(?i)(?<![A-Za-z0-9])((?:[A-Za-z0-9]+[_-])*"
    r"(password|passwd|pass|pwd|secret|token|key|apikey|credential|credentials|bearer)"
    r"(?:[_-][A-Za-z0-9]+)*)[\"']?\s*[:=]\s*[\"']?([^\s\"',#}\]]+)")
_PASSWORD_WORDS = {"password", "passwd", "pass", "pwd"}
_AUTH_HEADER = re.compile(r"(?i)\bauthorization\s*[:=]\s*[\"']?(bearer|basic|token|digest)\s+[A-Za-z0-9+/=._~-]{8,}")

_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b")
_ALLOWED_EMAIL_DOMAINS = re.compile(
    r"(^|\.)(users\.noreply\.[a-z0-9.-]+|noreply\.[a-z0-9.-]+|example\.(com|org|net)|example|invalid|test|localhost)$",
    re.I)
_ALLOWED_EMAIL_LOCAL = re.compile(r"^(no-?reply|noreply\+.*)$", re.I)

# Values that name or point to a secret instead of holding one.
_REFERENCE = re.compile(r"^(\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|<[^>]*>|\{\{.*\}\}|null|none|true|false|"
                        r"network|environment|relay|x{3,}|\*{3,}|\.{3})$", re.I)

MAX_BYTES = 2_000_000


def _looks_secret(value: str, word: str = "") -> bool:
    if _REFERENCE.match(value):
        return False
    # Code (a call, an index) or a URL (url-credentials covers those) is not a secret value.
    if any(c in value for c in "()[]{}\\") or re.match(r"^[a-z][a-z0-9+.-]*://", value):
        return False
    if word.lower() in _PASSWORD_WORDS:
        return len(value) >= 6 and not re.fullmatch(r"[a-z]+(?:[._/-][a-z0-9]+)*", value)
    if len(value) < 12:
        return False
    classes = sum(bool(re.search(p, value)) for p in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]"))
    if classes < 2:
        return False
    # A plain name made of words, such as a file name or a field reference, is not a secret.
    if re.fullmatch(r"[a-z]+(?:[._/-][a-z0-9]+)*", value):
        return False
    return True


def scan_text(text: str, path: str = "") -> list[dict]:
    """Findings in one text: [{path, line, kind}], never the secret itself."""
    findings = []
    for n, line in enumerate(text.splitlines(), 1):
        kinds = set()
        for kind, pattern in _PATTERNS:
            if pattern.search(line):
                kinds.add(kind)
        for m in _ASSIGN.finditer(line):
            if _looks_secret(m.group(3), m.group(2)):
                kinds.add("assignment")
        if _AUTH_HEADER.search(line):
            kinds.add("auth-header")
        for m in _EMAIL.finditer(line):
            local, domain = m.group(1), m.group(2)
            if not (_ALLOWED_EMAIL_DOMAINS.search(domain) or _ALLOWED_EMAIL_LOCAL.match(local)):
                kinds.add("email-address")
        for kind in sorted(kinds):
            findings.append({"path": path, "line": n, "kind": kind})
    return findings


def _files(paths, base: Path | None):
    for p in paths:
        p = Path(p)
        if not p.exists():
            raise NotFound(f"no such path: {p}")
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and ".git" not in f.relative_to(p).parts:
                    yield f
        else:
            yield p


def scan(paths, base: str | Path | None = None) -> list[dict]:
    """Scan files and folders. Binary files and files over 2 MB are skipped."""
    base = Path(base) if base else None
    findings = []
    for f in _files(paths, base):
        data = f.read_bytes()
        if len(data) > MAX_BYTES or b"\0" in data:
            continue
        shown = f.as_posix()
        if base is not None:
            try:
                shown = f.resolve().relative_to(base.resolve()).as_posix()
            except ValueError:
                pass
        findings.extend(scan_text(data.decode("utf-8", errors="replace"), shown))
    return findings


def cli(argv: list[str], ctx) -> dict:
    """``secrets scan <path>...``: exit 1 with the findings if any."""
    argv = list(argv)
    if not argv or argv[0] != "scan" or len(argv) < 2:
        raise UsageError("usage: secrets scan <path>...")
    findings = scan(argv[1:])
    if findings:
        err = CheckFailed(f"{len(findings)} possible secret(s) found")
        err.result = {"findings": findings}
        raise err
    return {"findings": []}
