"""Lays the T16 genericity project out: one made-up project with three factories.

development and content are the real types (types/development/, types/content/),
each with a made-up factory file; website is still a sketch (types/_sketches/
website.yaml). The content factory was a sketch too until the real type replaced
it (content-type T3). Everything is made up; no outside service is called.
"""
import copy
import re
import shutil
from pathlib import Path

import yaml

from nslib.hashing import digest_tree

CORE = Path(__file__).resolve().parents[2]
SKETCHES = CORE / "types" / "_sketches"
DEV_TYPE = CORE / "types" / "development"
CONTENT_TYPE = CORE / "types" / "content"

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
  calendar: files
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
# A made-up relay (relay plan T4): the website sketch's host tool reaches its routes through it.
NIGHTSHIFT += f"""\
relay:
  version: "{(CORE / 'relay' / 'VERSION').read_text().strip()}"
  url: https://relay.example.invalid
  routes: [health, keys, uptime, status, deploys, logs, rollback]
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

# The made-up project's content factory, as the sketch had it. Another factory as a
# source is named by its name in this project, so it is set here and not in the type.
CONTENT_FACTORY = {
    "factory": "content",
    "goals": [{"id": "G1", "what": "Posts go out on schedule",
               "measure": "verified publish_post effects per week, from the ledger",
               "target": ">= 2 a week", "review": "weekly"}],
    "envelope": {"threads_at_once": 1},
    "asks_per_day": 2,
    "intake": [{"kind": "post-request", "from": ["owner", "orchestrator", "factory:dev"],
                "needs": ["what", "audience", "publish-by"], "primary": True}],
    "targets": [{"name": "profile", "kind": "profile", "url": "https://social.example/acme"}],
}

PROJECT_PRINCIPLES = "\n".join(f"| P{n} | rule {n} | why | who |" for n in range(1, 13)) + "\n"


def _yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def principle_ids(text: str) -> list:
    return re.findall(r"^\| ([A-Z]+\d+) \|", text, flags=re.M)


def sketch(name: str) -> dict:
    """The four parts a genericity test reads: type, registry, principles (ids) and factory.

    For content they come from the real type plus CONTENT_FACTORY; for website, from its sketch file."""
    if name == "content":
        t = _yaml(CONTENT_TYPE / "type.yaml")
        return {"type": t, "registry": _yaml(CONTENT_TYPE / t["registry"]),
                "principles": principle_ids((CONTENT_TYPE / t["principle_pack"]).read_text(encoding="utf-8")),
                "factory": copy.deepcopy(CONTENT_FACTORY)}
    return _yaml(SKETCHES / f"{name}.yaml")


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
    content = root / "factories" / "content"
    shutil.copytree(CONTENT_TYPE, content / "type")
    write(content / "factory.yaml", dump(CONTENT_FACTORY))
    lock(content, "content")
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
