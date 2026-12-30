---
plan: core-follow-ups-2
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Core follow-ups 2: gaps found in S3, S5 and S9 reviews

## Goal and why

Serves G1 ("plus fixes for problems found while using nightshift"). Reviews of S3, S5 and S9 left gaps that no running plan owns. The first one matters most: since S5 T4, `status rebuild` lists the daily report and weekly review schedules for any project whose nightshift.yaml sets their times, so a project initialised before this version would gain schedules the owner never approved. The owner approves every schedule, so that must be fixed before the next release.

## Scope

1. A steward report schedule (`daily_report`, `weekly_review`) appears in status/schedules.json only after an applied change switched it on. Setting a time in the config, or running a new skill version, never adds one by itself.
2. `ns.py report shown NUMBER [--day DATE]` exposes the deadline check (`nslib.report.shown_in`) as a command, so the orchestrator doesn't call a library function.
3. The lead's status records why an off-track goal is off track and the proposed fix: optional `reason` and `fix` on each goal reading, which the weekly review already reads. Plan rows gain `since` so a plan's wait is measured from when it was opened.
4. Ending fixes: a task marked `close` in an end block is closed through the task store adapter, not only archived with the folder; a second /factory init can't be proposed while one waits after a remove; /factory remove raises each outside to-do once even when two factories share a setup step.

## Out of scope

- Splitting docs/cli.md by command group (it would touch every running item's docs at once; proposed for after stage 2's running plans finish).
- The other-model adapter refusing HTTP redirects: S9 T2 does it (its brief adds the adapter folder to its touches).
- An AUDIT.md generator reading archive/: no such generator exists yet.

## Design

All paths are in `nightshift-core/`.

- **Report schedules (D1).** The change path's schedules step records the steward schedule keys it switched on in a new field of the change record, `schedules_on` (a list of `steward`, `daily_report`, `weekly_review`; schemas/records/change.json, its template and docs/formats.md). `build_schedules` lists the steward's daily run as today, and lists `daily_report` and `weekly_review` only when an applied change (not withdrawn, not undone by a later remove) switched that key on. Init switches all three on, since the owner approves init's card. A project already initialised gets the two new ones only through an owner-approved change. The steward's schedule check compares against the same list, so it never flags a schedule that wasn't approved. docs/cli.md (`status rebuild`'s schedules.json line) and roles/steward.md (`schedules` check) say so.
- **report shown.** `ns.py report shown NUMBER [--day DATE]`, any role, read-only. Result: `files` (every report file of that day, `-2` and later included, and weekly reviews, whose `shown` holds the number) and `shown` (true/false). roles/orchestrator.md's deadline step uses the command.
- **Goal reasons.** Goal readings gain optional `reason` and `fix` (short strings) in `schemas/records/status.json` and in `schemas/records/run-record.json` (and its template), since the weekly review reads both; plan rows gain `since` (ISO time the plan PR or card was opened). roles/lead.md says a lead fills `reason` and `fix` when a goal is off track, and reports a goal's value in the unit of its target. flow.py uses plan `since` for the plan stage's wait when present, else the earliest run record as now.
- **Ending fixes.** apply.py's hand-over step closes each `close` task through the task store's `close` operation (the files store and any other); init's proposal is refused (exit 3) while another init change waits; remove's to-dos are grouped by topic. docs/cli.md (`change propose`), commands/factory.md and docs/formats.md's end block text say so.

### Order with other running work

Shared files: nslib/status.py (S6 T2, S2 T4), nslib/apply.py, nslib/report.py, ns.py (S9 T2, S2 T4), docs/cli.md and docs/formats.md (most plans; inside this plan T1 goes first, then T2 and T3, then T4), roles/orchestrator.md and roles/lead.md (S6 T4, S7 T5, S9 T4), schemas/records/status.json, nslib/flow.py. Each task starts after other plans' running tasks on its files are merged; one task per file at a time.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. No outside effect.

## Acceptance checks

Frozen for version 1 (P7).

1. An applied change records `schedules_on`. With `daily_report` and `weekly_review` set in nightshift.yaml and no applied change that switched them on, `status rebuild` lists only the steward's daily run; after init, or after an approved change that switches them on, it lists all three; after /factory remove, none. The steward's schedule check uses the same list. Tested.
2. `report shown` returns the files and true for a number in a day's first report, in a `-2` file and in a weekly review, and false otherwise; it writes nothing; orchestrator.md's deadline step uses it; cli.md describes it. Tested.
3. A goal reading with `reason` and `fix` validates in status.json and in a run record, and the weekly review prints them; a plan row with `since` validates and flow.json measures the plan wait from it. lead.md says when to fill them and that values are in the target's unit. Tested.
4. An end with a `close` task calls the task store's close operation (tested with the files store and a fake store); a second init proposal while one waits exits 3; remove over two factories sharing a setup step raises that to-do once. Tested.
5. docs/cli.md, docs/formats.md and the role files describe each change once, in the PR that makes the old text stale (type principle D2). Generic: no vendor, tool or factory name; `secrets scan` and the genericity check pass; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); one CHANGELOG entry under Unreleased.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. Until T1 merges, no new skill version is released (the orchestrator's switch needs the owner's approval anyway).

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 is minor and settled.
