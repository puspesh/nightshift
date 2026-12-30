"""Ids made without coordination, and files that are never overwritten.

An id is ``<role>-<yyyymmdd>T<hhmmss>Z-<4 random>``, for example
``orchestrator-20261230T095803Z-k4f2``. Many agents write at once with no
shared counter, so the role, the time to the second and four random
characters keep ids apart. The id goes in the file name, and a file that
already exists is never replaced (spec: "Ids are made without coordination").

Short numbers the owner types (R-, L-, P-numbers) are not made here; they are
given out through the ledger by numbers.py.
"""

from __future__ import annotations

import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

from . import UsageError

ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
RAND_LEN = 4
ROLE_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
ID_RE = re.compile(
    r"^(?P<role>[a-z][a-z0-9]*(?:-[a-z0-9]+)*)"
    r"-(?P<time>\d{8}T\d{6}Z)"
    r"-(?P<rand>[a-z0-9]{%d})$" % RAND_LEN
)
TIME_FORMAT = "%Y%m%dT%H%M%SZ"
NEW_ID_TRIES = 5


class IdError(UsageError, ValueError):
    """A role or id that doesn't follow the format (exit code 2)."""


def check_role(role: str) -> str:
    """Return the role if it is a lowercase slug such as ``website-lead``."""
    if not isinstance(role, str) or not ROLE_RE.match(role):
        raise IdError(
            f"role {role!r} must be lowercase letters, digits and single hyphens, "
            "starting with a letter"
        )
    return role


def new_id(role: str, now: datetime | None = None, rand: str | None = None) -> str:
    """Make an id from the role, the UTC time to the second and 4 random characters.

    ``now`` and ``rand`` exist for tests; callers leave them out.
    """
    check_role(role)
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        raise IdError("now must be timezone-aware")
    if rand is None:
        rand = "".join(secrets.choice(ALPHABET) for _ in range(RAND_LEN))
    elif len(rand) != RAND_LEN or any(c not in ALPHABET for c in rand):
        raise IdError(f"rand must be {RAND_LEN} characters from {ALPHABET}")
    stamp = now.astimezone(timezone.utc).strftime(TIME_FORMAT)
    return f"{role}-{stamp}-{rand}"


def parse_id(value: str) -> tuple[str, datetime, str]:
    """Split an id into (role, UTC time, random part); raise IdError if malformed."""
    m = ID_RE.match(value or "")
    if not m:
        raise IdError(f"not a nightshift id: {value!r}")
    when = datetime.strptime(m["time"], TIME_FORMAT).replace(tzinfo=timezone.utc)
    return m["role"], when, m["rand"]


def is_id(value: str) -> bool:
    return bool(ID_RE.match(value or ""))


def write_new(path: str | os.PathLike, data: bytes | str) -> Path:
    """Write ``data`` to ``path`` only if nothing is there yet.

    Raises FileExistsError if the path exists. The content is written to a
    temporary file first and then linked into place, so a reader never sees
    a half-written record and a crash leaves no partial file at ``path``.
    Some network mounts refuse hard links; then it falls back to an
    exclusive create, which still refuses to overwrite.
    """
    path = Path(path)
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(f"refusing to overwrite {path}")
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "xb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp, path)  # atomic, fails if path exists
        except FileExistsError:
            raise FileExistsError(f"refusing to overwrite {path}") from None
        except OSError:
            # No hard links here (some network mounts): exclusive create instead.
            with open(path, "xb") as fh:
                fh.write(data)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
    return path


def write_new_with_id(
    directory: str | os.PathLike,
    role: str,
    data: bytes | str,
    suffix: str = ".md",
) -> tuple[str, Path]:
    """Make a fresh id, write ``data`` to ``<directory>/<id><suffix>``, return (id, path).

    If the name is already taken (same role, same second, same 4 characters)
    it tries a new id, a few times, and never overwrites.
    """
    directory = Path(directory)
    for _ in range(NEW_ID_TRIES):
        ident = new_id(role)
        try:
            return ident, write_new(directory / f"{ident}{suffix}", data)
        except FileExistsError:
            continue
    raise FileExistsError(f"no free id for role {role!r} in {directory} after {NEW_ID_TRIES} tries")
