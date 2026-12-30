"""A made-up project for the flow tests: one factory `dev` (type limits and its own), fixed clock."""
import json
from pathlib import Path

from nslib import records

NOW = "2026-12-30T10:00:00Z"
POLICY = "a" * 64


def ago(minutes: int, now: str = NOW) -> str:
    t = records.parse_time(now).timestamp() - minutes * 60
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Project:
    def __init__(self, root: Path, task_store="files", factories=("dev",)):
        self.root = root
        self.n = 0
        names = ", ".join(factories)
        (root / "nightshift.yaml").write_text(
            f"time_zone: UTC\nfactories: [{names}]\nservices: {{task_store: {task_store}}}\n"
            "stage_wait_limits: {queue: 1h}\n")
        for f in factories:
            (root / f"factories/{f}/type").mkdir(parents=True)
            (root / f"factories/{f}/type/type.yaml").write_text("type: devtype\nstage_wait_limits: {build: 3h}\n")
            (root / f"factories/{f}/factory.yaml").write_text(f"factory: {f}\nstage_wait_limits: {{review: 30m}}\n")

    def _id(self, role="orchestrator"):
        self.n += 1
        return f"{role}-20261230T0{self.n:05d}Z-{self.n:04d}"

    def md(self, rel, fields):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(records.join_front_matter(fields))
        return fields.get("id")

    def intake(self, received, kind="request", triaged=None, factory="dev"):
        iid = self._id()
        fields = {"id": iid, "kind": kind, "received_at": received}
        if triaged:
            fields["triaged_at"] = triaged
        return self.md(f"factories/{factory}/intake/{iid}.md", fields)

    def status(self, factory="dev", area=None, **fields):
        name = f"status-{area}.json" if area else "status.json"
        p = self.root / "factories" / factory / name
        p.write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "factory": factory, **fields}))

    def run(self, timeline, plan=None, started=None, factory="dev"):
        rid = self._id("dev-lead")
        fields = {"id": rid, "factory": factory, "timeline": timeline,
                  "trigger": {"kind": "request", "at": started or NOW}}
        if plan:
            fields["plan"] = plan
        return self.md(f"factories/{factory}/runs/2026-12/{rid}.md", fields)

    def event(self, kind, at, factory="dev", **fields):
        eid = self._id()
        base = {"id": eid, "kind": kind, "role": "orchestrator", "factory": factory, "written_at": at,
                "source": {"kind": "file", "id": "x"}, "hash": POLICY, "policy_hash": POLICY}
        self.md(f"ledger/2026-12/{eid}.md", {**base, **fields})
        return eid

    def waiting(self, items):
        p = self.root / "status" / "waiting.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"skill": "0.1.0", "written_at": NOW, "items": items}))

    def ctx(self, role="orchestrator", now=NOW):
        return records.make_ctx(self.root, role=role, now=records.parse_time(now))
