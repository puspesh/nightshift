---
plan: host
version: 1
---

# The host role, rollback and host readings: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). Nothing starts until the owner approves the plan.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Add the fake host adapter and the host effects | build | nightshift-core/adapters/host/fake/adapter.yaml; nightshift-core/adapters/host/fake/fake_host.js; nightshift-core/registry/effects/rollback_previous.yaml; nightshift-core/registry/effects/promote.yaml; nightshift-core/tests/host/test_fake_host.py | | acceptance check 2 has passing tests; suite passes | S |
| T2 | Add the host routes and deploy events to the relay core | build | nightshift-core/relay/core.js; nightshift-core/relay/SHIM.md; nightshift-core/relay/test/host.test.js; nightshift-core/tests/relay/local_relay.py; nightshift-core/tests/relay/test_relay_host.py | T1 | acceptance check 1 has passing tests; suite passes | M |
| T3 | Add host readings and the rollback pre-check | build | nightshift-core/skill/nightshift-core/scripts/nslib/host.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/docs/cli.md; nightshift-core/schemas/config/definition.schema.json; nightshift-core/docs/config.md; nightshift-core/docs/genericity-check.md; nightshift-core/tests/host/test_precheck.py | T2 | acceptance check 3 has passing tests; suite passes | M |
| T4 | Add the after-rollback steps and the steward's deploy check | build | nightshift-core/skill/nightshift-core/scripts/nslib/effects.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/skill/nightshift-core/roles/lead.md; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/docs/adapters.md; nightshift-core/docs/formats.md; nightshift-core/schemas/records/run-record.json; nightshift-core/tests/host/test_after_rollback.py | T3 | acceptance check 4 has passing tests; suite passes | M |
| T5 | Cover rollback end to end and write the change entry | check | nightshift-core/tests/e2e/test_e2e_rollback.py; nightshift-core/skill/nightshift-core/changelog.d/host-T5.md | T4 | acceptance check 5; one change entry file, changelog.d/host-T5.md; whole suite passes on the merged base branch | S |

## Graph

- Wave 1: T1.
- Wave 2: T2, after T1 (its tests use the fake host).
- Wave 3: T3, after T2.
- Wave 4: T4, after T3.
- Wave 5: T5, the integration step; its review covers S15 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 1 | 5 | 2 | 16h |
