"""relay T3: the builtin uptime adapter (plan relay v1, acceptance check 3).

Runs relay/test/uptime.test.js under ``node --test`` (the checks, check_state through the uptime route,
an outside service's mapping, closed_by test) and checks the adapter's manifest and the key schema.
Without node these tests fail, never skip.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
SCRIPTS = CORE / "skill" / "nightshift-core" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from nslib import records  # noqa: E402

RELAY = CORE / "relay"
ADAPTER = CORE / "adapters" / "uptime" / "builtin"


def test_the_uptime_checks_pass_their_node_tests():
    node = shutil.which("node")
    assert node, "node is not installed: the relay's tests need it (they fail rather than skip)"
    out = subprocess.run([node, "--test", str(RELAY / "test" / "uptime.test.js")], cwd=CORE, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stdout[-4000:] + out.stderr[-2000:]
    assert re.search(r"^# pass [1-9][0-9]*$", out.stdout, re.M)
    assert re.search(r"^# fail 0$", out.stdout, re.M)


def _validator(schema_path):
    jsonschema = pytest.importorskip("jsonschema")
    referencing = pytest.importorskip("referencing")
    docs = [json.loads(p.read_text()) for p in (CORE / "schemas").rglob("*.json")]
    reg = referencing.Registry().with_resources(
        [(d["$id"], referencing.Resource.from_contents(d)) for d in docs if "$id" in d])
    return jsonschema.Draft202012Validator(json.loads(schema_path.read_text()), registry=reg)


def test_the_builtin_manifest_is_valid_and_says_what_the_contract_says():
    man = records.parse_yaml((ADAPTER / "adapter.yaml").read_text())
    _validator(CORE / "schemas/adapters/uptime.schema.json").validate(man)
    assert man["adapter"] == "builtin" and man["role"] == "uptime"
    assert man["operations"] == ["list_checks", "check_state"]
    assert man["capabilities"] == {"incident_id": True, "recovered_event": True, "retries_on_error": True,
                                   "notifies_owner": False, "reached_via": "relay", "checks_by": "relay"}
    assert not (ADAPTER / "inbound.js").exists()  # its checks run in the relay: no webhook to map


def test_a_test_key_closed_by_test_validates():
    v = _validator(CORE / "schemas/records/relay-event.json")
    key = {"id": "relay-test:2026-12-31T02:00:00Z", "monitor": "relay-test", "factory": "example-site",
           "severity": "low", "incident": None, "opened_at": "2026-12-31T02:00:00Z",
           "closed_at": "2026-12-31T02:00:00Z", "closed_by": "test", "last_still_down_at": None,
           "events": ["ev-20261231T020000Z-0001"], "test": True}
    key_schema = dict(v.schema["$defs"]["key"], **{"$defs": v.schema["$defs"], "$id": v.schema["$id"] + "#key"})
    errors = list(type(v)(key_schema, registry=v._registry).iter_errors(key))
    assert not errors, errors
    formats = (CORE / "docs" / "formats.md").read_text()
    assert "or `test` for a test alert's own key, closed at once" in formats


def test_shim_md_names_the_probe():
    text = (RELAY / "SHIM.md").read_text()
    assert "config.probe(url, timeout_ms)" in text and "seven things" in text
