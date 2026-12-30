"""Helpers for the orchestrator dry run (T11).

There is no conftest.py here on purpose: other test folders import theirs by
name, and a second one would shadow it. test_dry_run.py imports from here.

``Project`` builds a small switched-on project in a temp folder from the T6
test project (one made-up development-style factory, ``dev``), and seeds the
``change`` ledger event that approved its config, so ``config check-hash``
passes as it would after ``/factory init`` and ``/factory new``. Every step
after that goes through ``ns.py`` exactly as the orchestrator and a lead call
it, in-process, with a fixed clock per step.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
for p in (SCRIPTS, CORE / "tests" / "validate"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import ns  # noqa: E402
import t6_project  # noqa: E402
from nslib.effective import files_to_body  # noqa: E402

# The thread and card ids below are made up; they stand in for the platform's.
OWNER_MESSAGE = "message:cmsg_01OwnerAsks"
CARD = "card_01ExampleCard"
CARD_DECISION = "card:dec_01ExampleDecision"
THREADS = {"orchestrator": "cmsg_01Orchestrator", "steward": "cmsg_01Steward",
           "lead": "cmsg_01LeadOld", "lead-new": "cmsg_01LeadNew"}


class Project:
    def __init__(self, tmp_path: Path):
        spec = t6_project.good_spec()
        del spec["factories"]["content"]
        spec["nightshift"]["factories"] = ["dev"]
        self.root = t6_project.write_project(Path(tmp_path) / "nightshift", spec)
        self.tmp = Path(tmp_path)
        self._n = 0

    # ------------------------------------------------------------ running ns.py

    def ns(self, role: str, *args, now: str, body: str | None = None):
        """Run one ns.py command as ``role``. Returns (exit code, JSON result)."""
        argv = ["--root", str(self.root), "--role", role, "--now", now]
        if body is not None:
            self._n += 1
            f = self.tmp / f"body-{self._n}.md"
            f.write_text(body)
            args = (*args, "--from", str(f))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = ns.main([*argv, *args])
        lines = out.getvalue().strip().splitlines()
        assert len(lines) == 1, out.getvalue()
        return code, json.loads(lines[0])

    def ok(self, role: str, *args, now: str, body: str | None = None) -> dict:
        code, out = self.ns(role, *args, now=now, body=body)
        assert code == 0, out
        return out

    # ------------------------------------------------------------ files

    def json(self, rel: str) -> dict:
        return json.loads((self.root / rel).read_text())

    def json_yaml(self, rel: str) -> dict:
        from nslib.records import parse_yaml
        return parse_yaml((self.root / rel).read_text())

    def seed_approved_config(self, now: str) -> list:
        """The change events /factory init and /factory new would have written, each with a copy of the
        approved files: one for the project's nightshift.yaml, one for the factory."""
        events = []
        for factory, files, command in (
                (None, ("nightshift.yaml",), "/factory init"),
                ("dev", ("factories/dev/factory.yaml", "factories/dev/type.lock.yaml"), "/factory new devtype")):
            copies = {rel: (self.root / rel).read_text() for rel in files}
            change_id = f"orchestrator-20261230T08000{len(events)}Z-seed"
            path = t6_project.write_change(self.root, change_id, copies, factory=factory, command=command)
            args = ["ledger", "append", "change", "--source", f"file:{path.relative_to(self.root)}",
                    "--set", f"change={change_id}"]
            if factory:
                args += ["--factory", factory]
            events.append(self.ok("orchestrator", *args, now=now, body=files_to_body(copies))["id"])
        return events

def fm(fields: dict, text: str = "") -> str:
    """A record body: front matter in the docs/formats.md subset, then free text."""
    return "---\n" + t6_project.dump(fields) + "\n---\n" + (f"\n{text}\n" if text else "")
