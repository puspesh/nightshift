# Decisions: steward-full

## D1: cleanups are owner to-dos, not agent deletions

- size: minor
- status: settled
- options: an effect type that deletes a branch or draft after the owner's approval; an owner to-do with the command to run by hand
- choice: an owner to-do
- why: the spec says "Puspesh approves deletions" and nothing needs deleting fast; a to-do adds no effect type, no undo question and no new grant.
- decided_by: dev-lead
- decided_at: 2026-12-30T16:58:00Z
- supersedes: none
- source: spec, "The steward: the orchestrator's helper": "Proposes cleanups such as old branches and drafts. Puspesh approves deletions."

## D2: proposal duplicates are matched by content, and taken work blocks while open

- size: minor
- status: settled
- options: match on origin (with its line) and text hash; match on content (the origin without its line number, plus the text hash) and let a taken proposal block while its work is open
- choice: content. A candidate's duplicate key is its kind, its origin without any line number (the repo and path; the check id; the goal id) and its text hash, the text trimmed of surrounding whitespace. An earlier proposal with the same key blocks a new one while it is open (no lead decision), forever once rejected, and, once taken, while a run record of the factory whose trigger names that intake item has no result, or no such run record exists yet. Once that run has a result, a candidate with the same key may be filed again.
- why: matching the line number files a TODO again whenever lines above it move, and a taken proposal that stops blocking is filed again up to the weekly cap, which sends leads the same work twice. The run record is where the core already records that work on an intake item is open or closed, so no new field is needed.
- decided_by: dev-lead
- decided_at: 2026-12-30T18:42:00Z
- supersedes: none
- source: none

## D3: the cleanups list never names a default or base branch

- size: minor
- status: settled
- options: leave out protected branches only when their tip can be read; always leave out the repo's default branch and the factory's base branch, whatever can or can't be read
- choice: always leave them out. A branch is protected when it is the repo's default branch (from the code host) or a base branch in the factory's code host tool options. When the default branch can't be read, the check lists nothing for that repo and raises a "can't run" flag naming the repo instead of guessing.
- why: the owner deletes from this list by hand, so one wrong line could delete the branch every factory builds on. Failing closed costs one flag; a guess could cost the base branch.
- decided_by: dev-lead
- decided_at: 2026-12-30T19:02:00Z
- supersedes: none
- source: none

## D4: three readings T1's contracts left open

- size: minor
- status: settled
- options: leave them in the lead's log and the briefs; record them here, where the owner approves them
- choice: record them here. They were given in the T4 and T6 briefs and are built (PRs 158 and 164). The plan's version stays 3: no task row changes, and every task is already merged, so a new version would only re-create done tasks. approval-rules goes to version 3 because its T3 row changes.
- why: 1) `counts_per_action` keys are `<factory>:<action>`, because a streak is counted per factory, and no auto proposal is made for an action that is `never_auto`, unverifiable or has no undo. 2) In the settings merge, `auto_after.runs` uses `replace` (any change is the owner's), and `days` and `proposals_per_week` use `down`, read through the existing config reader. 3) The weekly part "Rules that keep being broken" keeps only rule events `suspended` or `revoked`; findings repeated on 3 or more days go to "What keeps going wrong", so each finding is listed once.
- decided_by: dev-lead
- decided_at: 2026-12-31T03:00:00Z
- supersedes: none
- source: none
