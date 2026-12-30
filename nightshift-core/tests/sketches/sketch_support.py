"""Lays the T16 sketches (types/_sketches/*.yaml) out as one made-up project.

The project has three factories: development (the real type), content and
website (the sketches). Everything is made up; no outside service is called.
"""
import shutil
from pathlib import Path

import yaml

from nslib.hashing import digest_tree

CORE = Path(__file__).resolve().parents[2]
SKETCHES = CORE / "types" / "_sketches"
DEV_TYPE = CORE / "types" / "development"

NIGHTSHIFT = """\
skill: nightshift-core 0.1
time_zone: UTC
repos: [app, site]
repo_settings:
  app:
    address: example-owner/app
    visibility: private
  site:
    address: example-owner/site
    visibility: private
services:
  code_host: github
  task_store: files
  host: examplehost
  uptime: examplewatch
commit_author:
  name: Example Owner
  email: "1234567+example-owner@users.noreply.github.com"
threads_max: 8
incident_slots: 1
steward: "07:00"
models:
  default: opus
  reviewer: fable
factories: [dev, content, website]
"""

DEV_FACTORY = """\
factory: dev
scope:
  app: ["**"]
areas:
  - name: code
    lead: dev-lead
    scope:
      app: ["**"]
provides: [release]
"""

PROJECT_PRINCIPLES = "\n".join(f"| P{n} | rule {n} | why | who |" for n in range(1, 13)) + "\n"


def sketch(name: str) -> dict:
    return yaml.safe_load((SKETCHES / f"{name}.yaml").read_text(encoding="utf-8"))


def dump(data) -> str:
    """One line per value: the core's YAML subset has no folded strings."""
    return yaml.safe_dump(data, sort_keys=False, width=10 ** 6)


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def lock(fdir: Path, type_name: str):
    write(fdir / "type.lock.yaml", "\n".join([
        f"type: {type_name}",
        'version: "0.1.0"',
        "source:",
        "  repo: example-owner/nightshift",
        '  commit: "0123abc"',
        f'hash: "{digest_tree(fdir / "type")}"',
        'locked_at: "2026-12-30T10:00:00Z"',
        "change: orchestrator-20261230T100000Z-ab12",
    ]) + "\n")


def pin_sketch(root: Path, name: str):
    s = sketch(name)
    fdir = root / "factories" / s["factory"]["factory"]
    write(fdir / "type" / "type.yaml", dump(s["type"]))
    write(fdir / "type" / "registry.yaml", dump(s["registry"]))
    write(fdir / "type" / "principles.md",
          "\n".join(f"| {i} | a rule of the {name} type | why | who |" for i in s["principles"]) + "\n")
    write(fdir / "factory.yaml", dump(s["factory"]))
    lock(fdir, s["type"]["type"])
    return fdir


def build_project(root: Path) -> Path:
    """nightshift/ with a development, a content and a website factory."""
    write(root / "nightshift.yaml", NIGHTSHIFT)
    write(root / "principles.md", PROJECT_PRINCIPLES)
    dev = root / "factories" / "dev"
    shutil.copytree(DEV_TYPE, dev / "type")
    write(dev / "factory.yaml", DEV_FACTORY)
    lock(dev, "development")
    pin_sketch(root, "content")
    pin_sketch(root, "website")
    return root


# --- running the core on the project ---------------------------------------------

import contextlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402

import ns  # noqa: E402
from nslib import records  # noqa: E402

NOW = "2026-12-30T10:00:00Z"


def run(root, role, *args, now=NOW):
    """Run one ns.py command in-process. Returns (exit code, output dict)."""
    out = io.StringIO()
    argv = ["--root", str(root), "--role", role, "--now", now, *[str(a) for a in args]]
    with contextlib.redirect_stdout(out):
        code = ns.main(argv)
    return code, json.loads(out.getvalue())


def ok(root, role, *args, now=NOW):
    code, out = run(root, role, *args, now=now)
    assert code == 0, out
    return out


def record_file(root, name: str, fields: dict, body: str = "") -> Path:
    path = Path(root).parent / "scratch" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(records.join_front_matter(fields, body), encoding="utf-8")
    return path
