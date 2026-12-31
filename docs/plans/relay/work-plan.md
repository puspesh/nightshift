---
plan: relay
version: 1
---

# Relay and uptime: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). Nothing starts until the owner approves the plan. No platform shim is built (R-14).

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define the relay contract, its route table and the inbound fields | doc | nightshift-core/docs/adapters.md; nightshift-core/docs/formats.md; nightshift-core/schemas/adapters/uptime.schema.json; nightshift-core/schemas/records/relay-event.json; nightshift-core/schemas/config/relay-routes.schema.json; nightshift-core/tests/config/test_relay_schemas.py | | acceptance check 1; schema tests pass | S |
| T2 | Build the relay core, its shim interface and the local relay | build | nightshift-core/relay/core.js; nightshift-core/relay/SHIM.md; nightshift-core/relay/VERSION; nightshift-core/relay/test/core.test.js; nightshift-core/tests/relay/test_relay_core.py; nightshift-core/tests/relay/local_relay.py | T1 | acceptance check 2 has passing tests; suite passes | M |
| T3 | Build the first uptime adapter, the relay's own checks | build | nightshift-core/adapters/uptime/builtin/adapter.yaml; nightshift-core/relay/checks.js; nightshift-core/relay/test/uptime.test.js; nightshift-core/tests/relay/test_uptime_adapter.py | T2 | acceptance check 3 has passing tests; suite passes | S |
| T4 | Add relay health and keys, tools.json health and the setup to-dos | build | nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/skill/nightshift-core/scripts/nslib/relay.py; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/skill/nightshift-core/scripts/nslib/validate.py; nightshift-core/skill/nightshift-core/scripts/nslib/setup_todos.py; nightshift-core/docs/cli.md; nightshift-core/docs/config.md; nightshift-core/tests/relay/test_relay_cli.py | T2 | acceptance check 4 has passing tests; suite passes | M |
| T5 | Cover the relay path end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_e2e_relay.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T3; T4 | acceptance check 5; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1.
- Wave 2: T2, after T1.
- Wave 3, in parallel: T3 and T4, after T2; they touch different files.
- Wave 4: T5, the integration step; its review covers S13 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 5 | 2 | 12h |
