---
plan: incidents
version: 1
---

# Triage, incidents and the alert path: work plan

Paths are from the repo root. Each task is one branch and one PR into `nightshift-core` (type principle D1), reviewed on another model (P9), at most 2 rounds (P8). Nothing starts until the owner approves the plan and relay v1 has merged.

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Add the alert sender to the relay core | build | nightshift-core/relay/core.js; nightshift-core/relay/SHIM.md; nightshift-core/relay/test/alert.test.js; nightshift-core/tests/relay/local_relay.py; nightshift-core/tests/relay/test_relay_alert.py | | acceptance check 1 has passing tests; suite passes | S |
| T2 | Add the triage role, triage line and triage take | build | nightshift-core/skill/nightshift-core/roles/triage.md; nightshift-core/skill/nightshift-core/scripts/nslib/triage.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/docs/cli.md; nightshift-core/tests/incidents/test_triage.py | | acceptance check 2 has passing tests; suite passes | M |
| T3 | Add the incident record and the steward's incidents check | build | nightshift-core/skill/nightshift-core/scripts/nslib/incidents.py; nightshift-core/skill/nightshift-core/scripts/ns.py; nightshift-core/docs/cli.md; nightshift-core/skill/nightshift-core/scripts/nslib/records.py; nightshift-core/skill/nightshift-core/scripts/nslib/steward.py; nightshift-core/skill/nightshift-core/roles/steward.md; nightshift-core/docs/formats.md; nightshift-core/schemas/records/incident.json; nightshift-core/skill/nightshift-core/templates/records/incident.md; nightshift-core/tests/templates/test_templates.py; nightshift-core/tests/incidents/test_incidents.py | T2 | acceptance check 3 has passing tests; suite passes | M |
| T4 | Describe the alert path in the orchestrator and lead roles | doc | nightshift-core/skill/nightshift-core/roles/orchestrator.md; nightshift-core/skill/nightshift-core/roles/lead.md; nightshift-core/skill/nightshift-core/scripts/nslib/status.py; nightshift-core/tests/incidents/test_alert_roles.py | T3 | acceptance check 4; suite passes | S |
| T5 | Cover the alert path end to end and write the CHANGELOG entry | check | nightshift-core/tests/e2e/test_e2e_incident.py; nightshift-core/skill/nightshift-core/CHANGELOG.md | T1; T4 | acceptance check 5; one CHANGELOG entry under Unreleased; whole suite passes on the merged base branch | S |

## Graph

- Wave 1, in parallel: T1 and T2, after relay v1 T2 and T4; they touch different files.
- Wave 2: T3, after T2 (both change ns.py's command table through docs/cli.md and records).
- Wave 3: T4, after T3.
- Wave 4: T5, the integration step; its review covers S14 as a whole.

## Envelope

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| 2 | 5 | 2 | 12h |
