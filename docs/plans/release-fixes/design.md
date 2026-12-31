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
2. **One summary request, not one a day.** When a steward run has more flags than `steward_requests_per_run`, it files the rest as one summary request. The summary request gets a fixed topic, so a later run joins the open one and files nothing, the same way every other steward request works. No request file is ever edited. Its question holds no count: it points to the steward's newest report, which has the current count and list. Once nothing is over the cap, the run's report names the open summary request in a `summary_done` field, and roles/orchestrator.md says the orchestrator withdraws a request named there. That is a field in the report, not a new request. docs/cli.md (`steward run`, `steward check`) and docs/config.md (`steward_requests_per_run`) say so, and roles/steward.md where it describes the summary. The dry run (`steward check`) shows the same.

## Out of scope

Everything else held from reviews goes in core-follow-ups-6.

## Effects

None outside. Each task is `merge_code_pr` on the auto rule once the plan is approved (R-10).

## Acceptance checks

Frozen for version 1 (P7).

1. After `package.py --release`, CHANGELOG.md has an empty "## Unreleased" heading above the new version, with every earlier entry and every entry file under the new version, once each; a second run after a stop loses and repeats nothing; a release with no entries is refused. Tested.
2. Three steward runs over a backlog larger than the cap leave one open summary request, filed by the first run and joined by the next two, with no request file changed; its question points to the newest report; `steward check` shows the same; once nothing is over the cap, the report's `summary_done` names that request and no new request is filed. The steward report schema and template carry `summary_done`, and roles/orchestrator.md's withdraw line has a doc test; a request named in `summary_done` that is still open on the next run is flagged. Tested.
3. Whole suite passes (`python3 -m pytest -q` in nightshift-core/), one change entry file per task in changelog.d/, no vendor name, secrets scan clean.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR.

- Nothing is edited, so nothing earlier is lost: the open summary request stays as filed, and each run's count is in that run's own report.
- If the orchestrator doesn't act on `summary_done`, the summary request stays open and points to a report saying nothing is left. The steward flags a request named in `summary_done` that is still open on its next run.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; D1 to D7. No exceptions.

## Open decisions

None for the owner.
