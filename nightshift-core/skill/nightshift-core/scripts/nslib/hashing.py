"""One sha256 over normalized bytes, used for every hash nightshift records.

Approvals, policy versions, the type lock and effect content all cite a
hash, and the same content must give the same hash whoever computes it
(the orchestrator, a validator thread, or Puspesh with sha256sum). So
there is a single function, ``digest``, and everything else calls it.

Normalization applies only to UTF-8 text, so that an editor's choices
don't change the hash:
- a leading byte-order mark is dropped;
- CRLF and lone CR become LF;
- trailing newlines become exactly one (empty text stays empty).
Bytes that are not valid UTF-8 are hashed as they are.

Hashes are lowercase hex, 64 characters, with no prefix. ``short`` gives
the first four characters that Puspesh types in "approve R-88 4f2c".
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

BOM = b"\xef\xbb\xbf"
SHORT_LEN = 4


def normalize(data: bytes | str) -> bytes:
    """Return the bytes that get hashed (see the module docstring)."""
    if isinstance(data, str):
        data = data.encode("utf-8")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    if text.startswith("\ufeff"):
        text = text[1:]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    stripped = text.rstrip("\n")
    if stripped:
        text = stripped + "\n"
    elif text:
        text = ""  # only newlines: same as empty
    return text.encode("utf-8")


def digest(data: bytes | str) -> str:
    """The one hash function: sha256 hex of normalize(data)."""
    return hashlib.sha256(normalize(data)).hexdigest()


def digest_file(path: str | os.PathLike) -> str:
    return digest(Path(path).read_bytes())


def digest_tree(root: str | os.PathLike) -> str:
    """Hash a folder, such as a factory's pinned ``type/``.

    Lists every file below ``root`` (hidden files and folders skipped),
    sorts by relative POSIX path, and hashes the lines
    ``<relative path>\\t<digest of file>\\n``. Renaming, adding or changing
    a file changes the result; file times and permissions don't.
    """
    root = Path(root)
    if not root.is_dir():
        raise NotADirectoryError(str(root))
    lines = []
    for p in sorted(root.rglob("*"), key=lambda q: q.relative_to(root).as_posix()):
        rel = p.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if p.is_file():
            lines.append(f"{rel.as_posix()}\t{digest_file(p)}\n")
    return digest("".join(lines))


def short(full: str) -> str:
    """First four characters of a hash, as Puspesh types them."""
    if len(full) < SHORT_LEN:
        raise ValueError("hash too short")
    return full[:SHORT_LEN].lower()


def matches(full: str, typed: str) -> bool:
    """True if ``typed`` (a full or short hash) matches ``full``. Needs at least 4 characters."""
    typed = (typed or "").strip().lower()
    return len(typed) >= SHORT_LEN and full.lower().startswith(typed)
