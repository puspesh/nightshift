#!/usr/bin/env python3
"""Package the core skill as a zip that claude.ai can take as an uploaded skill.

    python3 tools/package.py [--out DIR] [--allow-dirty]
    python3 tools/package.py --check DIR_OR_ZIP
    python3 tools/package.py --release

The zip holds one folder, ``nightshift-core/``, with SKILL.md at its top, so
that the upload finds ``nightshift-core/SKILL.md``. Into it go the skill
folder (``skill/nightshift-core/``) and everything ns.py and the roles read
when no repo is around: the contract docs, the schemas, the effect registry,
the adapters and the factory types, and the control page
(``control-page/``, with its sample days) the orchestrator publishes. ns.py looks for each of them in its own
skill folder first, so the unpacked zip runs on its own.

A ``SOURCE.yaml`` records the master repo and commit the zip was built from,
so ``/factory new`` can pin a type taken from the package (which is not a git
checkout) to that commit.

Before writing, the package is checked (``check``): the SKILL.md front matter
and size limits for an uploaded skill, every relative link inside it, the
VERSION against the CHANGELOG, the control page's files, and a secrets scan. Any problem stops the build.

``--release`` is the release PR's step, run once VERSION holds the new version: it moves
CHANGELOG.md's "## Unreleased" entries under that version, leaving the heading empty, adds each entry file of
``changelog.d/`` after them and removes those files (``release``). The folder itself is
never packaged: its entries reach the package through CHANGELOG.md.

Standard library only. The zip is reproducible: sorted entries, fixed times.
"""

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]  # nightshift-core/ in the repo
SKILL_SRC = CORE / "skill" / "nightshift-core"
NAME = "nightshift-core"

# What goes into the package, beside the skill folder: (source under CORE, place in the package).
EXTRA = [
    ("docs/cli.md", "docs/cli.md"),
    ("docs/formats.md", "docs/formats.md"),
    ("docs/config.md", "docs/config.md"),
    ("docs/adapters.md", "docs/adapters.md"),
    ("docs/plan-tasks.md", "docs/plan-tasks.md"),
    ("schemas", "schemas"),
    ("registry", "registry"),
    ("adapters", "adapters"),
    ("types", "types"),
    ("control-page", "control-page"),
]
# The control page the orchestrator publishes from the package (roles/orchestrator.md, "The control page").
CONTROL_PAGE = ("control-page/index.html", "control-page/app.js", "control-page/state.js", "control-page/style.css",
                "control-page/samples/days.json")
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".git"}
SKIP_SUFFIXES = {".pyc", ".pyo"}
ENTRIES = "changelog.d"  # one file per change entry, in the skill folder (changelog.d/README.md)
ENTRY_RE = re.compile(r"^(?P<plan>[a-z0-9]+(?:-[a-z0-9]+)*)-T(?P<task>[1-9][0-9]*)\.md$")
ZIP_TIME = (2026, 1, 1, 0, 0, 0)

# Limits for an uploaded skill. claude.ai's help page and the Agent Skills
# specification (agentskills.io/specification) give the name and description
# rules; the size budget is the API's upload limit for a skill (30 MB), since
# claude.ai publishes none of its own. SKILL.md is kept under 500 lines, as
# the skills guide advises.
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
NAME_MAX = 64
RESERVED_WORDS = ("anthropic", "claude")
DESCRIPTION_MAX = 1024
FRONT_MATTER_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
SKILL_MD_MAX_LINES = 500
SIZE_MAX = 30 * 1024 * 1024
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


class PackageError(Exception):
    """The package can't be built, or fails a check."""


# --------------------------------------------------------------------------
# Building


def _wanted(path: Path) -> bool:
    return not (SKIP_PARTS & set(path.parts)) and path.suffix not in SKIP_SUFFIXES and path.is_file()


def _skipped_type(rel: Path) -> bool:
    """types/_name/ holds sketches, not types a project can use."""
    return len(rel.parts) > 1 and rel.parts[0] == "types" and rel.parts[1].startswith("_")


def collect() -> dict[str, bytes]:
    """Package path (under nightshift-core/) -> bytes, from the repo."""
    files: dict[str, bytes] = {}
    for p in sorted(SKILL_SRC.rglob("*")):
        if _wanted(p) and p.relative_to(SKILL_SRC).parts[0] != ENTRIES:
            files[p.relative_to(SKILL_SRC).as_posix()] = p.read_bytes()
    for src, dst in EXTRA:
        base = CORE / src
        if base.is_file():
            files[dst] = base.read_bytes()
            continue
        if not base.is_dir():
            raise PackageError(f"missing {src} in the repo")
        for p in sorted(base.rglob("*")):
            rel = Path(dst) / p.relative_to(base)
            if _wanted(p) and not _skipped_type(rel):
                if rel.as_posix() in files:
                    raise PackageError(f"{rel} would be packaged twice")
                files[rel.as_posix()] = p.read_bytes()
    return files


# --------------------------------------------------------------------------
# The release step: change entries into CHANGELOG.md


def entry_files(skill: Path = SKILL_SRC) -> list[Path]:
    """The change entry files, by plan and then task number. A file with another name stops it."""
    found = [p for p in (skill / ENTRIES).glob("*") if p.name != "README.md"] if (skill / ENTRIES).is_dir() else []
    bad = sorted(p.name for p in found if not ENTRY_RE.match(p.name))
    if bad:
        raise PackageError(f"{ENTRIES}/ holds files not named <plan>-<task>.md: {', '.join(bad)}")
    return sorted(found, key=lambda p: (ENTRY_RE.match(p.name)["plan"], int(ENTRY_RE.match(p.name)["task"])))


def release(skill: Path = SKILL_SRC) -> list[str]:
    """Collect the change entries under VERSION's section of CHANGELOG.md and remove their files.

    Entries already under "## Unreleased" come first, as they are, and an empty "## Unreleased" heading is
    left above the new version (plans approved before core-follow-ups-5 still write there). CHANGELOG.md is
    written before any file is removed, so a run that stopped between the two is finished by the next one:
    no entry is lost or added twice. Returns the names of the files removed."""
    version = (skill / "VERSION").read_text(encoding="utf-8").strip()
    log = skill / "CHANGELOG.md"
    text = log.read_text(encoding="utf-8")
    paths = entry_files(skill)
    entries = [p.read_text(encoding="utf-8").strip() for p in paths]
    for p, entry in zip(paths, entries):
        if not entry.startswith("### ") or re.search(r"^##? ", entry, re.M):
            raise PackageError(f"{ENTRIES}/{p.name} must start with a ### heading and hold no # or ## heading")
    parts = re.split(r"^(?=## )", text, flags=re.M)  # the intro, then one part per section
    heads = [part.splitlines()[0].strip() if part else "" for part in parts]
    at = heads.index("## Unreleased") if "## Unreleased" in heads else None
    waiting = parts[at].partition("\n")[2].strip() if at is not None else ""
    if f"## {version}" in heads:
        # Released already: only a run that stopped before removing the files is finished here.
        done = parts[heads.index(f"## {version}")]
        if waiting or any(entry not in done for entry in entries):
            raise PackageError(f"CHANGELOG.md already has a section for {version}: set VERSION to the new version first")
    else:
        old = waiting
        if at is not None:
            parts.pop(at)
        where = at if at is not None else next((i for i, h in enumerate(heads) if h.startswith("## ")), len(parts))
        body = "\n\n".join(b for b in [old, *entries] if b)
        if not body:
            raise PackageError(f"nothing to release: no entry under Unreleased or in {ENTRIES}/")
        parts[:where] = ["".join(parts[:where]).rstrip("\n") + "\n\n"]
        # An empty "## Unreleased" stays above the new version, for plans that still write there.
        parts[1:1] = ["## Unreleased\n\n", f"## {version}\n\n{body}\n" + ("\n" if parts[1:] else "")]
        tmp = log.with_name(".CHANGELOG.md.tmp")
        tmp.write_text("".join(parts), encoding="utf-8")
        tmp.replace(log)
    for p in paths:
        p.unlink()
    return [p.name for p in paths]


def _git(*args) -> str:
    out = subprocess.run(["git", "-C", str(CORE), *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise PackageError(f"git {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout.strip()


def source(allow_dirty: bool) -> dict:
    """The master repo (owner/name) and the commit the package is built from."""
    dirty = bool(_git("status", "--porcelain", "--", "."))
    if dirty and not allow_dirty:
        raise PackageError("nightshift-core/ has uncommitted changes; commit them or pass --allow-dirty")
    url = _git("remote", "get-url", "origin")
    m = re.search(r"[/:]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$", url)
    if not m:
        raise PackageError("can't tell the master repo from the origin remote")
    src = {"repo": m.group(1), "commit": _git("rev-parse", "HEAD")}
    if dirty:
        src["dirty"] = "true"  # built with uncommitted changes: a test build, never a release
    tag = subprocess.run(["git", "-C", str(CORE), "describe", "--tags", "--exact-match", "HEAD"],
                         capture_output=True, text=True)
    if tag.returncode == 0 and tag.stdout.strip():
        src["tag"] = tag.stdout.strip()
    return src


def source_yaml(src: dict) -> bytes:
    lines = ["# Where this package was built from. Written by tools/package.py; read by",
             "# /factory new to pin a type taken from the package to its commit."]
    lines += [f"{k}: \"{v}\"" for k, v in src.items()]
    return ("\n".join(lines) + "\n").encode()


def build(out_dir: Path, *, allow_dirty: bool = False, src: dict | None = None) -> Path:
    files = collect()
    files["SOURCE.yaml"] = source_yaml(src or source(allow_dirty))
    problems = check_files(files)
    if problems:
        raise PackageError("the package fails its checks:\n- " + "\n- ".join(problems))
    version = files["VERSION"].decode().strip()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{NAME}-{version}.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in sorted(files):
            info = zipfile.ZipInfo(f"{NAME}/{rel}", ZIP_TIME)
            info.external_attr = (0o755 if rel.endswith(".py") else 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, files[rel])
    path.write_bytes(buf.getvalue())
    return path


# --------------------------------------------------------------------------
# Checks


def front_matter(text: str) -> dict:
    """The SKILL.md front matter: one `key: value` per line (the form uploads read)."""
    if not text.startswith("---\n"):
        raise PackageError("SKILL.md must start with a front matter block (---)")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise PackageError("SKILL.md front matter has no closing ---")
    out = {}
    for line in text[4:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0] in " \t" or ":" not in line:
            raise PackageError(f"SKILL.md front matter line isn't `key: value`: {line!r}")
        key, _, value = line.partition(":")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key.strip()] = value
    return out


def check_skill_md(text: str, folder: str = NAME) -> list[str]:
    problems = []
    try:
        fm = front_matter(text)
    except PackageError as exc:
        return [str(exc)]
    name, desc = fm.get("name", ""), fm.get("description", "")
    if not NAME_RE.match(name) or len(name) > NAME_MAX:
        problems.append(f"name {name!r}: lowercase letters, digits and single hyphens, at most {NAME_MAX}")
    if any(w in name for w in RESERVED_WORDS):
        problems.append(f"name {name!r} holds a reserved word")
    if name != folder:
        problems.append(f"name {name!r} must match the folder name {folder!r}")
    if not desc:
        problems.append("description is empty")
    if len(desc) > DESCRIPTION_MAX:
        problems.append(f"description is {len(desc)} characters, over {DESCRIPTION_MAX}")
    if "<" in desc or ">" in desc:
        problems.append("description holds angle brackets")
    extra = set(fm) - FRONT_MATTER_KEYS
    if extra:
        problems.append(f"front matter keys not in the skills specification: {sorted(extra)}")
    lines = text.count("\n")
    if lines >= SKILL_MD_MAX_LINES:
        problems.append(f"SKILL.md is {lines} lines, over {SKILL_MD_MAX_LINES - 1}")
    return problems


def check_links(files: dict[str, bytes]) -> list[str]:
    """Every relative link in a packaged markdown file points at a packaged file or folder."""
    problems = []
    names = set(files)
    folders = {str(Path(n).parent.as_posix()) for n in names}
    while True:
        more = {str(Path(f).parent.as_posix()) for f in folders} - folders
        if not more:
            break
        folders |= more
    for rel, data in sorted(files.items()):
        if not rel.endswith(".md"):
            continue
        text = data.decode("utf-8")
        text = re.sub(r"```.*?```", "", text, flags=re.S)
        for target in LINK_RE.findall(text):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
                continue
            target = target.split("#")[0]
            resolved = (Path("/pkg") / Path(rel).parent / target).resolve()
            try:
                inside = resolved.relative_to("/pkg").as_posix()
            except ValueError:
                problems.append(f"{rel}: link {target} leaves the package")
                continue
            if inside not in names and inside.rstrip("/") not in folders:
                problems.append(f"{rel}: link {target} points at nothing in the package")
    return problems


def check_files(files: dict[str, bytes]) -> list[str]:
    problems = []
    if "SKILL.md" not in files:
        return ["no SKILL.md at the top of the package"]
    problems += check_skill_md(files["SKILL.md"].decode("utf-8"))
    version = files.get("VERSION", b"").decode().strip()
    if not re.match(r"^\d+\.\d+\.\d+$", version):
        problems.append(f"VERSION {version!r} isn't MAJOR.MINOR.PATCH")
    elif f"## {version}" not in files.get("CHANGELOG.md", b"").decode():
        problems.append(f"CHANGELOG.md has no section for {version}")
    if "scripts/ns.py" not in files:
        problems.append("no scripts/ns.py")
    problems += [f"no {rel}: the control page is incomplete" for rel in CONTROL_PAGE if rel not in files]
    size = sum(len(b) for b in files.values())
    if size > SIZE_MAX:
        problems.append(f"the package is {size} bytes, over {SIZE_MAX}")
    problems += check_links(files)
    problems += _secrets(files)
    return problems


def _secrets(files: dict[str, bytes]) -> list[str]:
    sys.path.insert(0, str(SKILL_SRC / "scripts"))
    from nslib import secrets
    out = []
    for rel, data in sorted(files.items()):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        out += [f"{f['path']}:{f['line']}: {f['kind']}" for f in secrets.scan_text(text, rel)]
    return out


def read_package(path: Path) -> dict[str, bytes]:
    """Files of a zip or an unpacked folder, keyed by their path under nightshift-core/."""
    if path.is_dir():
        base = path / NAME if (path / NAME / "SKILL.md").is_file() else path
        return {p.relative_to(base).as_posix(): p.read_bytes() for p in sorted(base.rglob("*")) if p.is_file()}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        bad = [n for n in names if not n.startswith(f"{NAME}/")]
        if bad:
            raise PackageError(f"entries outside the {NAME}/ folder: {bad[:3]}")
        return {n[len(NAME) + 1:]: z.read(n) for n in names if not n.endswith("/")}


# --------------------------------------------------------------------------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--out", default=str(Path(tempfile.gettempdir()) / "nightshift-package"))
    p.add_argument("--allow-dirty", action="store_true")
    p.add_argument("--check", metavar="DIR_OR_ZIP")
    p.add_argument("--release", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.check:
            problems = check_files(read_package(Path(a.check)))
            for line in problems:
                print(line)
            return 1 if problems else 0
        if a.release:
            print("\n".join(release()) or f"no files in {ENTRIES}/")
            return 0
        waiting = [e.name for e in entry_files()]
        if waiting:
            print(f"not in this package's CHANGELOG.md yet (run --release first): {', '.join(waiting)}", file=sys.stderr)
        path = build(Path(a.out), allow_dirty=a.allow_dirty)
    except PackageError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
