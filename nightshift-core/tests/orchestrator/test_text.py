"""The orchestrator's text (T11): roles/orchestrator.md, replies.md, replacement.md.

- orchestrator.md is a role record of kind orchestrator.
- Every ns.py command, principle id, relative link and ledger kind these files cite exists.
- No vendor names: the files hold for any factory (CLAUDE.md, "How to build").
- The wake routine keeps the spec's order.
"""
import json
import re
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skill" / "nightshift-core"
SCHEMAS = ROOT / "schemas" / "records"
CLI = (ROOT / "docs" / "cli.md").read_text()
FILES = [SKILL / "roles" / "orchestrator.md", SKILL / "replies.md", SKILL / "replacement.md"]
PRINCIPLES = {f"P{n}" for n in range(1, 13)}
# Small fix 4 in the work plan adds `agents end`; orchestrator.md uses it only "where docs/cli.md lists it".
PENDING_IN_CLI = {"agents end"}
VENDORS = ["github", "vercel", "beads", "openai", "notion", "slack"]  # the skill runs on Claude, so its own paths may name it


def front_matter(path):
    _, fm, body = path.read_text().split("---\n", 2)
    return yaml.safe_load(fm), body


def test_orchestrator_is_a_role_record():
    schemas = [json.loads(p.read_text()) for p in SCHEMAS.glob("*.json")]
    registry = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in schemas])
    role = next(s for s in schemas if s["$id"].endswith("/role.json"))
    fields, body = front_matter(FILES[0])
    Draft202012Validator(role, registry=registry).validate(fields)
    assert fields["name"] == fields["kind"] == "orchestrator"
    assert fields["tools"] == []
    assert "## Instructions" in body


def cli_commands():
    table = CLI.split("| Command | Module | Built by |")[1].split("\n\n")[0]
    return {c for row in table.splitlines()[2:] for c in re.findall(r"`([a-z-]+)`", row.split("|")[1])}


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_cited_commands_exist_in_cli(path):
    top, used = cli_commands(), set()
    for span in re.findall(r"`([^`]+)`", path.read_text()):
        words = span.split()
        if words and words[0] == "ns.py":
            words = words[1:]
        if len(words) >= 2 and words[0] in top and re.fullmatch(r"[a-z-]+", words[1]):
            used.add(" ".join(words[:2]))
    missing = sorted(c for c in used if f"`{c}" not in CLI and c not in PENDING_IN_CLI)
    assert not missing, f"commands not in docs/cli.md: {missing}"


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_cited_principles_and_links_exist(path):
    text = path.read_text()
    assert set(re.findall(r"\bP\d+\b", text)) <= PRINCIPLES
    for target in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", text):
        assert (path.parent / target).exists(), f"{path.name}: broken link {target}"


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_ledger_kinds_exist(path):
    kinds = set(json.loads((SCHEMAS / "ledger-event.json").read_text())["properties"]["kind"]["enum"])
    for kind in re.findall(r"`ledger append ([a-z-]+)", path.read_text()):
        assert kind in kinds, kind
    for kind in re.findall(r"an? `([a-z-]+)` event", path.read_text()):
        assert kind in kinds, kind


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_no_vendor_names(path):
    text = path.read_text().lower()
    found = [v for v in VENDORS if re.search(rf"\b{v}\b", text)]
    assert not found, found


def test_wake_routine_keeps_the_spec_order():
    # change resume comes before the hash check: a half-applied change would read as a mismatch.
    body = front_matter(FILES[0])[1].split("### The wake routine")[1].split("\n### ")[0]
    steps = re.findall(r"^\d+\. \*\*([^*]+)\*\*", body, re.M)
    assert steps == ["Load.", "Half-applied changes.", "Versions and hashes.", "Announcements.",
                     "What woke you, urgent first.", "Records.", "Status.", "Checkpoint."]
