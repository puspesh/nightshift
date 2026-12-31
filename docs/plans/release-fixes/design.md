---
plan: release-fixes
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Fixes needed before the next release

## Goal and why

Serves G1. The next release carries the plain daily report and the steward's request cap to the project. Two things would go wrong once it ships: the release step deletes the "## Unreleased" heading that plans approved before core-follow-ups-5 still write under, and the steward's new summary request adds one more open request every day while a backlog lasts. This small plan fixes both before the release PR is cut.

## Scope

1. **The release keeps "## Unreleased".** `package.py --release` moves the entries under "## Unreleased" into the new version's section and today removes the heading. It now leaves an empty "## Unreleased" heading above the new version, so a task of an older plan (Beads is the one still running) has a place to write. A release with nothing under the heading and no entry files is still refused. changelog.d/README.md says the heading stays.
2. **One summary request, kept up to date.** When a steward run has more flags than `steward_requests_per_run`, it files the rest as one summary request. While an earlier summary request from the steward is still open, a run updates that one (its count, its pointer to the newest report) instead of filing a new one. Once nothing is left over, the run's report asks the orchestrator to withdraw it, since only the orchestrator writes a withdrawal. The dry run (`steward check`) shows the same.

## Out of scope

Everything else held from reviews goes in core-follow-ups-6.

## Effects

None outside. Each task is `merge_code_pr` on the auto rule once the plan is approved (R-10).

## Acceptance checks

Frozen for version 1 (P7).

1. After `package.py --release`, CHANGELOG.md has an empty "## Unreleased" heading above the new version, with every earlier entry and every entry file under the new version, once each; a second run after a stop loses and repeats nothing; a release with no entries is refused. Tested.
2. Three steward runs over a backlog larger than the cap leave one open summary request, updated each time; `steward check` shows the same; once nothing is over the cap, the report asks the orchestrator to withdraw it and no new summary request is filed. Tested.
3. Whole suite passes (`python3 -m pytest -q` in nightshift-core/), one change entry file per task in changelog.d/, no vendor name, secrets scan clean.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR.

- An update to an open request must not lose what it said before: the summary request's earlier text stays in the ledger as its past events; only its current count and pointer change.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; D1 to D7. No exceptions.

## Open decisions

None for the owner.
