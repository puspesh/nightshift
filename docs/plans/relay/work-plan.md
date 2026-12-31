---
plan: relay
version: 1
---

# Relay and uptime: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). Nothing starts until the owner approves the plan and answers O1 and O2. The table names the recommended answers (runtime `cloudflare`, uptime adapter `better-stack`). If the owner picks another option, the only change is those two folder names, in a version 2 of this table on the same card.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Define the relay contract, its route table and the inbound fields | doc | nightshift-core/docs/adapters.md; nightshift-core/docs/formats.md; nightshift-core/schemas/adapters/uptime.schema.json; nightshift-core/schemas/records/relay-event.json; nightshift-core/schemas/config/relay-routes.schema.json; nightshift-core/tests/config/test_relay_schemas.py | | acceptance check 1; schema tests pass | S |
| T2 | Build the relay template and its first runtime | build | nightshift-core/relay/core.js; nightshift-core/relay/VERSION; nightshift-core/relay/runtimes/cloudflare/; nightshift-core/relay/test/core.test.js; nightshift-core/tests/relay/test_relay_core.py; nightshift-core/tests/relay/local_relay.py; nightshift-core/docs/relay-setup.md | T1 | acceptance check 2 has passing tests; suite passes | M |
| T3 | Build the first uptime adapter | build | nightshift-core/adapters/uptime/better-stack/adapter.yaml; nightshift-core/adapters/uptime/better-stack/inbound.js; nightshift-core/adapters/uptime/better-stack/samples/; nightshift-core/relay/test/uptime.test.js; nightshift-core/tests/relay/test_uptime_adapter.py | T2 | acceptance check 3 has passing tests; suite passes | S |
| T4 | Add relay status and keys, its health and the route-table to-do | build | nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/skill/nightshift-core/scripts/nslib/relay.py; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/skill/nightshift-core/scripts/nslib/validate.py; nightshift-core/skill/nightshift-core/scripts/nslib/apply.py; nightshift-core/docs/cli.md; nightshift-core/docs/config.md; nightshift-core/tests/relay/test_relay_cli.py | T2 | acceptance check 4 has passing tests; suite passes | M |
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
