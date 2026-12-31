---
plan: core-follow-ups-5
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Core follow-ups 5: fixes from the first live 0.2.0 run

## Goal and why

Serves G1 ("plus fixes found while using nightshift"). The first live steward run on 0.2.0 (31 Dec) filed 84 requests where its dry run said 1, and five work proposals from code outside the factory's scope. Left as they are, they would reach the owner every day. This plan fixes those first, then the daily report's wording, then the smaller gaps held from reviews and the 0.2.0 release report (nightshift-releases/nightshift-core-0.2.0-switch.md, F2 to F4).

## Scope

In order of how often they reach the owner:

1. **The dry run shows what the real run files.** `steward check` today leaves out the "still unconfirmed after a second run" flags that `steward run` adds from the last run's `to_confirm` (carry_unconfirmed). The check computes them the same way, read-only, so a dry run and a real run agree on the count.
2. **One request per source.** Flags with the same source (one message or one card) become one request listing their events, not one each.
3. **A cap per run.** A run files at most `steward.requests_per_run` requests (default 5, a project setting that may only go down); the rest go into one summary request with their count and a pointer to the run's report.
4. **Card taps are read at their source.** Each tap on a card is its own project-chat message (kind activity, tool decide) with `chosen_by`, the card's `decision_id` and the `option_index`. An approval from a card cites that tap's message id as well as the card (`card:<decision id>` plus `tap:<message id>`, new source kind). The steward reads the tap by its id and confirms the chooser is the owner and the option matches the event's recorded `option`, so a card approval is confirmed at its source on the first run and never becomes a second-run flag. Approvals recorded before this change keep today's path (PR 181: `option` under `confirmed`). Typed messages are unchanged.
5. **Work proposals stay in scope (F3).** The TODO search runs on the factory's base branch (`options.base_branch`, else the default) and keeps only paths inside the factory's `scope`; a code host search that can't filter by path is filtered after.
6. **The daily report tells the owner what happened, in plain words (the owner, 31 Dec: "this doc has not much details abt PR or tasks jsut ids"; F2; reports/2026-12-31.md).**
   - **Done** is grouped by plan under the plan's readable title, with a count ("Content factory type: 3 tasks merged"). Each line says in plain words what changed for the owner, then a link to its PR. The words come from the effect's `short`, else the task's title from its plan, never the effect type; the first live report listed "merge_code_pr" nine times "and 93 more".
   - **In progress**, a new part: the tasks in build or review from the leads' status files and the task store, each in plain words (the task's title) with its PR link when one is open.
   - **Needs you** says what each decision is about (its request's `short` or title) and what happens on each answer, not just its R-number.
   - **Next** says schedules in plain words in the owner's time zone ("weekdays at 3 PM, the dev lead checks in", not `0 7 * * 1-5 dev-lead`) and lists the work coming up: plans waiting on the owner and the next tasks to start.
   - **No raw ids, action names or cron text** in any line the owner reads. R-, L- and P-numbers stay, since the owner answers by them, and each comes with its plain words. Ids stay in the front matter, where the steward and tests read them.
   - **The line limit.** The 15-line limit becomes 25 lines for Needs you, Done and In progress together, with Doc edits outside it as today. Over the limit, each part keeps its first lines and ends with "and N more in the control page" (D2).
   - **A one-line summary with each merge.** Every lead's `effect done` on a merge sets `short` to what changed in plain words and the PR number. roles/lead.md says so, and `effect done` warns when a merge has none.
7. **Older plan versions.** A lead's status lists only the versions it runs; `plans-store` treats a task from an older version of a listed plan as explained when the newer version carried or superseded it, and groups its flags per plan.
8. **Held small fixes:**
   - The calendar area-overlap rule treats the same calendar in two factories as an overlap.
   - Calendar entries aren't written through records.write_record (calendar-entry missing from KINDS).
   - types/content/roles/content-lead.md tells the lead to write the intent for owner-only effects, which `effect intent` refuses. It should say: ask for approval with the hash, then ask the orchestrator to write the intent.
   - docs/adapters.md's task store `close` row lacks the end change input.
   - `ns.py hash` needs a local copy of a file kept on the shared drive. Hashing a path on project files should work directly.
   - The plan template still says plan graph comes in stage 2.
   - `rule revoke` (and `rule suspend`, if it does the same) writes the rule file before its ledger event, so a stop between the two leaves a revoked rule with no event and a retry is refused. Write the event first, and let a retry finish a half-done revoke (reviewer's note on PR 204).
   - `lessons apply` checks the new text's hash against the accept, but not the old text, the doc or the place, so an accepted edit's target could change after the accept. The accept event should also carry the doc path and the old text's hash, and apply should refuse unless all three match (reviewer's note on PR 207).
   - commands/factory.md's end-steps list doesn't name the withdrawal of open doc edits (found by learning T6, PR 210).
9. **A second factory of one type (F4).** A second factory may name its own lead role, and `/factory new` sets intake `primary` per kind; apply's agents step checks the role for this factory, not by name only.
10. **One CHANGELOG file per entry.** Almost every integration PR now conflicts in CHANGELOG.md. Each task writes its entry as its own file, `changes/<plan>-<task>.md` in the skill folder, and the release step collects them into CHANGELOG.md under the new version and removes the collected files, in the release PR. A plan's "one CHANGELOG entry under Unreleased" check then means one entry file. CHANGELOG.md keeps its released sections as they are.

## Out of scope

- The learning review notes on PR 187 (decision origins from repo-held plans, lessons with no doc, never-sighted rules, conflict flags in the report, the files lessons apply may edit). Learning T4 to T6 are still running; whatever those leave open goes to a later follow-up.
- The incidents, host, Beads and website plans.

## Design

### Order with other running work

Shared files: steward.py and roles/steward.md (learning T6), report.py (learning T4), ns.py, validate.py, records.py, docs/cli.md, docs/formats.md, docs/config.md and docs/adapters.md (most plans). Each task here on one of those files starts after the other plans' running tasks on that file are merged. Inside this plan, T1 and T3 both change steward.py, so they run one after the other.

## Effects

No task makes an outside effect. Each task's code PR is `merge_code_pr`, merged on the auto rule once this plan is approved (R-10).

## Acceptance checks

Frozen for version 1 (P7).

1. On a copy of the live project files as they were after the 04:21Z run, `steward check` reports the same number of requests `steward run` files; flags sharing a source make one request; a run with more than the cap files the cap plus one summary; `requests_per_run` can only go down. Tested.
2. A card approval citing its tap is confirmed on the first run when the tap's chooser is the owner and its option matches; a tap by someone else, a different option or a missing tap is a flag; older approvals keep the PR 181 path; the orchestrator records `tap:` on every new card approval (roles/orchestrator.md, replies.md). Tested.
3. Work proposals: a TODO outside the factory's scope or off its base branch is never filed. On a copy of the live project files: Done is grouped by plan title with a count, each line in plain words with its PR link; In progress lists tasks in build or review with their PR links; Needs you says what each decision is about; Next shows schedules in plain words in the owner's time zone and the work coming up; no line the owner reads holds a ledger id, an effect type or cron text (tested by pattern); the 25-line limit holds with "and N more"; `effect done` on a merge without `short` warns. A task from an older version of a listed plan is explained; plans-store flags are grouped per plan. Tested.
4. Each held small fix in scope item 8 has a test, or a doc test where it is text only; a second factory of one type validates with its own lead name and applies its agents step; two PRs that each add a change entry file never conflict, and the release step collects every entry file into CHANGELOG.md once and removes it. Tested.
5. Generic: no vendor, tool or factory name; `secrets scan` and the genericity check pass; whole suite passes (`python3 -m pytest -q` in nightshift-core/), cited in each done report (type principle D5); one change entry file (scope item 10).

## Risks and rollback

safe to roll back: yes. Each task is a revert PR.

- Grouping and the cap hide a flag. Mitigation: the summary request names the count and the report lists every flag.
- A tap message can't be read in some session. Mitigation: the steward then lists it under `to_confirm`, as today, and it never counts as confirmed.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None for the owner. D1 and D2 are minor and settled. The owner can change the request cap (5) and the report's line limit (25) at approval.
