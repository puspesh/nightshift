"""One sha256 over normalized bytes, used for every hash nightshift records.

Approvals, policy versions, the type lock and effect content all cite a
hash, and the same content must give the same hash whoever computes it
(the orchestrator, a validator thread, or the owner with sha256sum). So
there is a single function, ``digest``, and everything else calls it.

Normalization applies only to UTF-8 text, so that an editor's choices
don't change the hash:
- a leading byte-order mark is dropped;
- CRLF and lone CR become LF;
- trailing newlines become exactly one (empty text stays empty).
Bytes that are not valid UTF-8 are hashed as they are.

Hashes are lowercase hex, 64 characters, with no prefix. ``short`` gives
the first four characters that the owner types in "approve R-88 4f2c".
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

from . import NotFound, UsageError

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

    Lists every file below ``root``, hidden ones included, so nothing
    added under ``type/`` escapes the lock; sorts by relative POSIX path;
    and hashes the lines ``<relative path>\\t<digest of file>\\n``.
    Renaming, adding or changing a file changes the result; file times
    and permissions don't.
    """
    root = Path(root)
    if not root.is_dir():
        raise NotADirectoryError(str(root))
    lines = []
    for p in sorted(root.rglob("*"), key=lambda q: q.relative_to(root).as_posix()):
        rel = p.relative_to(root)
        if p.is_file():
            lines.append(f"{rel.as_posix()}\t{digest_file(p)}\n")
    return digest("".join(lines))


def locate(path: str, root: str | os.PathLike, folder: bool = False) -> Path:
    """The file (or folder) a path names, for ``ns.py hash``: as given, or else relative to the project's
    ``nightshift/`` folder (the form every record uses) or to the project files that hold it. A relative path
    that names two different files is refused, so the wrong one is never hashed."""
    given, found = Path(path), []
    root = Path(root).absolute()
    for p in [given] if given.is_absolute() else [given, root / given, root.parent / given]:
        if (p.is_dir() if folder else p.is_file()) and not any(p.samefile(q) for q in found):
            found.append(p)
    if not found:
        raise NotFound(f"no such {'folder' if folder else 'file'}: {path}")
    if len(found) > 1:
        raise UsageError(f"{path} names more than one {'folder' if folder else 'file'}: "
                         f"{', '.join(str(p.absolute()) for p in found)}; give the full path")
    return found[0]


def cli(argv: list[str], ctx) -> dict:
    """``hash <path>|-`` and ``hash --tree <dir>`` (docs/cli.md, "id and hash")."""
    tree = argv[:1] == ["--tree"]
    if len(argv) != (2 if tree else 1):
        raise UsageError("usage: hash <path>|- or hash --tree <dir>")
    if tree:
        h = digest_tree(locate(argv[1], ctx.root, folder=True))
    elif argv[0] == "-":
        h = digest(sys.stdin.buffer.read())
    else:
        h = digest_file(locate(argv[0], ctx.root))
    return {"hash": h, "short": short(h)}


def short(full: str) -> str:
    """First four characters of a hash, as the owner types them."""
    if len(full) < SHORT_LEN:
        raise ValueError("hash too short")
    return full[:SHORT_LEN].lower()


def matches(full: str, typed: str) -> bool:
    """True if ``typed`` (a full or short hash) matches ``full``. Needs at least 4 characters."""
    typed = (typed or "").strip().lower()
    return len(typed) >= SHORT_LEN and full.lower().startswith(typed)
