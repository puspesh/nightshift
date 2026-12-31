"""Shared parts of the end-to-end tests (named uniquely, so no other conftest shadows it).

``packaged`` builds the skill zip with tools/package.py and unpacks it into an
empty folder outside the repo. ``Project`` runs that unpacked ns.py as a
separate process from an empty working folder, the way the orchestrator and
the agents call it, with a fake ``gh`` first on PATH (fake_gh.py). Nothing here
imports the repo's own nslib: every step goes through the packaged script.
Every value is made up.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE = HERE.parents[1]
sys.path.insert(0, str(CORE / "tools"))
sys.path.insert(0, str(HERE))
import fake_gh  # noqa: E402
import package  # noqa: E402

ADDRESS = "example-owner/nightshift"
BASE = "nightshift-core"
SOURCE = {"repo": ADDRESS, "commit": "0123456789abcdef0123456789abcdef01234567"}
CARD = "card:dec_01ExampleDecision"


def build_and_unpack(tmp: Path) -> tuple[Path, Path]:
    """(zip path, unpacked skill folder)."""
    zpath = package.build(tmp / "dist", src=SOURCE)
    dest = tmp / "unpacked"
    dest.mkdir()
    with zipfile.ZipFile(zpath) as z:
        z.extractall(dest)
    skill = dest / package.NAME
    for p in (skill / "scripts").rglob("*.py"):
        p.chmod(0o755)
    return zpath, skill


def fm(fields: dict, body: str = "") -> str:
    """Markdown with front matter; values written as JSON, which the YAML subset reads."""
    lines = [f"{k}: {json.dumps(v)}" for k, v in fields.items()]
    return "---\n" + "\n".join(lines) + "\n---\n" + (f"\n{body}\n" if body else "")


def block(rel: str, text: str, lang: str = "yaml") -> str:
    return f"```{lang} path={rel}\n{text.rstrip(chr(10))}\n```\n"


class Project:
    """One scratch project: project files, an empty working folder and a fake code host."""

    def __init__(self, tmp: Path, skill: Path):
        self.tmp, self.skill = tmp, skill
        self.files = tmp / "project-files"
        self.files.mkdir()
        self.root = self.files / "nightshift"
        self.cwd = tmp / "work"
        self.cwd.mkdir()
        self.bodies = tmp / "bodies"
        self.bodies.mkdir()
        self.gh_state = tmp / "gh-state.json"
        fake_gh.save(self.gh_state, fake_gh.new_state(ADDRESS, "main", [BASE]))
        bindir = tmp / "bin"
        bindir.mkdir()
        gh = bindir / "gh"
        gh.write_text(f"#!/bin/sh\nexec {sys.executable} -I {HERE / 'fake_gh.py'} \"$@\"\n")
        gh.chmod(0o755)
        self.env = {"PATH": f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}",
                    "FAKE_GH_STATE": str(self.gh_state), "HOME": str(tmp), "LANG": "C.UTF-8"}
        self.clock = 0
        self.n = 0

    # ------------------------------------------------------------- running ns.py

    def now(self) -> str:
        self.clock += 1
        return f"2026-12-30T{10 + self.clock // 3600:02d}:{self.clock // 60 % 60:02d}:{self.clock % 60:02d}Z"

    def body(self, text: str) -> Path:
        self.n += 1
        p = self.bodies / f"body-{self.n}.md"
        p.write_text(text)
        return p

    def run(self, role: str, *args, body: str | None = None):
        """Run the packaged ns.py once. Returns (exit code, JSON result)."""
        now = self.now()
        argv = [sys.executable, "-I", str(self.skill / "scripts" / "ns.py"), "--root", str(self.root),
                "--role", role, "--now", now, *[str(a) for a in args]]
        if body is not None:
            argv += ["--from", str(self.body(body))]
        out = subprocess.run(argv, cwd=self.cwd, env={**self.env, "FAKE_GH_NOW": now}, capture_output=True, text=True, timeout=60)
        lines = out.stdout.strip().splitlines()
        assert len(lines) == 1, f"{args}: stdout {out.stdout!r} stderr {out.stderr!r}"
        return out.returncode, json.loads(lines[0])

    def ok(self, role: str, *args, body: str | None = None) -> dict:
        code, out = self.run(role, *args, body=body)
        assert code == 0, (args, out)
        return out

    # ------------------------------------------------------------- the code host

    def gh(self) -> dict:
        return fake_gh.load(self.gh_state)

    def gh_do(self, fn, *args, **kw):
        state = self.gh()
        state["now"] = self.now()
        out = fn(state, *args, **kw)
        fake_gh.save(self.gh_state, state)
        return out

    # ------------------------------------------------------------- files

    def json(self, rel: str) -> dict:
        return json.loads((self.root / rel).read_text())

    def events(self, kind: str | None = None) -> list:
        args = ["ledger", "list"] + (["--kind", kind] if kind else [])
        return self.ok("orchestrator", *args)["events"]

    # ------------------------------------------------------------- the owner and the orchestrator

    def request(self, role: str, fields: dict, factory: str | None = None) -> str:
        base = {"factory": factory, "urgency": "today", "deadline": None, "blocks": [],
                "safe_default": "nothing happens", "why": "made-up scenario"}
        args = ["record", "write", "request"] + (["--factory", factory] if factory else [])
        return self.ok(role, *args, body=fm({**base, **fields}))["id"]

    def ask_owner(self, request_id: str, hash_: str) -> str:
        """The orchestrator numbers a request for the owner (and puts it on a card)."""
        return self.ok("orchestrator", "number", "give", "R", "--for", request_id, "--hash", hash_)["number"]

    def owner_approves(self, request_id: str, for_: str, hash_: str, source: str = CARD,
                       factory: str | None = None) -> str:
        """The owner approved; the orchestrator read the author by id and writes the event."""
        args = ["ledger", "append", "approval", "--source", source, "--hash", hash_,
                "--set", f"request={request_id}", "--set", f"for={for_}", "--set", "approved_by=owner"]
        if source.startswith("card:"):
            args += ["--set", "option=Approve"]  # the tapped option's label, as the orchestrator records it
        if factory:
            args += ["--factory", factory]
        return self.ok("orchestrator", *args)["id"]

    def approve_change(self, change: dict, factory: str | None = None) -> str:
        rid = self.request("orchestrator", {
            "kind": "approval", "short": change["short"] or "Approve a change", "what": f"Apply {change['id']}",
            "for": "change", "hash": change["hash"], "evidence": [f"file:{change['path']}"],
            "undo": "a new change back", "expires_at": "2027-01-06T10:00:00Z"}, factory)
        self.ask_owner(rid, change["hash"])
        return self.owner_approves(rid, "change", change["hash"], factory=factory)

    def validate(self, change_id: str) -> dict:
        code, out = self.run("validator", "config", "validate", "--all", "--change", change_id,
                             "--write-into-change")
        assert code == 0, out
        return out

    def drive(self, change_id: str, threads: dict) -> dict:
        """Do each orchestrator step `change apply` waits on, until the change is applied."""
        for _ in range(20):
            out = self.ok("orchestrator", "change", "apply", change_id)
            if out["applied"]:
                return out
            w = out["waiting_on"]
            if w["step"] == "agents":
                for role in w["left"]:
                    factory, kind = threads[role]
                    args = ["agents", "set", role, "--thread", f"cmsg_01Example{role.replace('-', '')}",
                            "--model", "opus"]
                    if factory:
                        args += ["--factory", factory, "--kind", kind]
                    self.ok("orchestrator", *args)
            elif w["step"] == "todos":
                for topic in w["left"]:
                    factory = topic.split(":")[1] if topic.split(":")[1] != "project" else None
                    self.request("orchestrator", {"kind": "todo", "short": "Setup step", "topic": topic,
                                                  "what": topic, "useful_until": "2027-01-30T10:00:00Z"},
                                 factory)
            else:
                self.ok("orchestrator", "change", "apply", change_id, "--did", w["step"])
        raise AssertionError(f"{change_id} never applied")
