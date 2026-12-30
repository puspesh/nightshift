---
plan: steward-full
version: 3
factory: nightshift-dev
area: core
lead: dev-lead
---

# S11 Steward in full: proposals, more cross-checks, auto proposals

## Goal and why

Serves G1 (stage 2 item S11). The core steward runs its checks, the index and the reports, and nothing else (roles/steward.md). The spec's "The steward: the orchestrator's helper" gives it more: AUDIT.md, stale and disagreeing docs, more cross-checks, counting verified runs for the move-to-auto proposal, work proposals, the "what keeps going wrong" review and cleanup proposals. Without them nothing ever moves an action to auto and nobody sees a stale doc.

## Scope

1. AUDIT.md, generated from run records and the ledger (archive/ included).
2. Stale context docs: a doc whose watched path or event is newer than its `verified_against` is flagged to its owner, who writes a lesson (S10).
3. More cross-checks, each a flag: triage hand-overs no lead took; tool use in run records against each role's grants; plans against the task store after runs (tasks a plan made that the store lacks, or store tasks no plan or intake item explains). The relay and host comparisons come with S13 and S15.
4. Moving to auto: the steward counts verified runs per action; after 10 verified runs in a row within 30 days with no undo (factory-type defaults, overridable), it proposes moving the action to auto as a request to the orchestrator, which raises it to the owner as a change. A demotion or a declined proposal starts the count again.
5. Work proposals: from TODOs in the factory's repos, failed checks and goal gaps, filed as `proposal` intake items with a duplicate check and a weekly cap per factory; a lead can reject one so it doesn't come back.
6. The "what keeps going wrong" review: principle drift (the same steward finding or review finding on 3 or more days) in the weekly review, beside the S5 sections; plus "actions proposed for auto" and "cleanups" sections.
7. Cleanup proposals: old branches and drafts the code host lists for a factory's repos. The steward flags them to the orchestrator; the orchestrator raises one owner to-do listing them; the owner deletes; agents never delete (D1). Run records and the ledger are never moved or deleted.
8. Read-only code host operations the above needs, added to the generic interface: `list_branches`, `list_drafts`, `search_code`, `commits_by_path`.

## Out of scope

- Comparing deploys through the relay (S13, S15) and the task store's actor log through a read-only clone (S8).
- Doc edits from lessons (S10).

## Design

All paths are in `nightshift-core/`. In this plan a bare D-number names a decision in decisions.md; the type's principles are written "type principle Dn".

### Code host operations

docs/adapters.md and schemas/adapters/code-host.schema.json gain four read-only operations: `list_branches` (name, last commit time), `list_drafts` (draft PRs with number, branch, updated time), `search_code` (query, returns path and line), `commits_by_path` (paths and since, returns commit ids and times). The first code host adapter implements them (T9). Where an adapter lacks one, the check that needs it raises a flag "can't run: code host has no <operation>", never silence.

### AUDIT.md

`ns.py audit build` (steward; also run by `steward run`): one section per factory (archive/ included, marked ended), listing runs newest first with their ledger event ids and the approvals and effects they cite, then project-level events. Rewritten only on change. A run record or event that can't be read is listed as unreadable.

### New checks (steward.py)

`stale-docs`, `handovers`, `tool-grants`, `plans-store`, and in T6 `cleanups`: each in `CHECKS`, each with its evidence, each turned into an `ask-orchestrator` request like the others. `stale-docs` reads the front matter `watch` and `verified_against` (a commit on the factory's code host or a date) and asks the code host's `commits_by_path` for commits touching the watched paths since then; with no code host it compares file times in project files.

### Moving to auto

`nslib/auto.py`: per factory and action, the run of checks in a row where each latest check is `verified`, oldest first; a check that is failed, unverifiable or still pending, or an undo, ends the streak. It is reset by a demotion (a change moving it back to approval) or a declined proposal (a `withdrawn` or rejected request for it). When the count reaches the threshold inside the window and the action isn't `never_auto`, `steward run` writes one `ask-orchestrator` request "propose auto: <factory> <action>" with the counts as evidence, once per streak. The orchestrator raises it to the owner as a `/factory` change card (a loosening); only the owner's approval moves it. Thresholds: `auto_after: {runs: 10, days: 30}` in the factory type's rules, overridable in a factory definition.

### Work proposals

`nslib/proposals.py`, run by `steward run`: candidates from TODO/FIXME lines in the factory's repos (the code host's `search_code`; without it, a flag), failed checks in the last day, and off-track goals. Each becomes an intake item of kind `proposal` (formats.md already lets the steward file proposals) unless a duplicate exists (same content, open, taken with its work open, or rejected; decision D2) or the factory reached its weekly cap (`proposals_per_week`, default 5). A lead rejects one with the existing `taken` decision `rejected`; a rejected proposal's hash is never proposed again. Each proposal names its source (repo path and line, check id, or goal id) and takes the lowest trust of what it was built from: text from a repo is untrusted on a public repo or wherever outside people can write; the lead reads quoted text as data (P11).

### Weekly review and cleanups

A `cleanups` check (steward.py) finds branches and draft PRs older than 14 days with no open task (`list_branches`, `list_drafts`) and flags them to the orchestrator as one `ask-orchestrator` request per run. The orchestrator raises one owner to-do listing them, with the command to delete each by hand (one to-do, so it doesn't use up the day's asks). report.py's weekly review gains "Actions proposed for auto" (the week's proposals and their outcome) and "Cleanups" (what was raised and whether it is done); schemas/records/weekly-review.json's parts list gains the three sections. "What keeps going wrong" lists findings repeated on 3 or more days, already counted by S5; this plan adds review findings from run records.

### Roles

steward.md drops "comes with stage 2" for these and lists each duty once; orchestrator.md says how it raises an auto proposal (a change card) and a cleanup (a to-do); lead.md says how a lead rejects a proposal.

T1 writes every contract in docs/cli.md and docs/formats.md without "exit 9 until built" sentences, so the build tasks don't need those files; a build task that finds the contract wrong stops and asks.

### Order with other running work

Shared files: the code host adapter (S9 T2 is on another adapter), nslib/steward.py (S10 T3), nslib/report.py (S10 T4), docs/cli.md and docs/formats.md (most plans), roles (S6 T4, S10 T6, S9 T4), schemas/config (core-follow-ups-2). Each task here starts after other plans' running tasks on its files are merged; one task per file at a time.

## Effects

Each task's code PR is `merge_code_pr`, approval in this hands-on factory. The plan is approved by merging its PR. Moving an action to auto is a loosening change the owner approves; nothing here deletes anything outside nightshift.

## Acceptance checks

Frozen for version 3 (P7). Version 2 changed only what decision D2 changed, and version 3 only what D3 changes; tasks not changed carry over.

1. formats.md and cli.md describe AUDIT.md, `audit build`, the four new checks, `auto_after`, `proposals_per_week` and the proposal and cleanup forms; the config schemas accept the two settings. Tested.
2. `audit build` lists every run and its events per factory, ended factories from archive/ included, and lists an unreadable file as unreadable. Tested.
3. Each new check flags its case and stays quiet otherwise: a stale doc (watched path newer than verified_against), a hand-over no lead took, a tool used without a grant, a plan task missing from the store and a store task no plan explains. Tested.
4. After 10 verified runs in a row in 30 days with no undo, one proposal request is written; a `never_auto` action, a demotion, a declined proposal, and a failed, unverifiable or pending check or an undo in the row each prevent or reset it; a second run doesn't repeat it; after the request the action is still `approval` in the rules in force and no change file exists. Tested.
5. Proposals are filed as intake items naming their source and trust, with a duplicate check by content (a TODO that moves to another line is not filed again; a proposal taken while its run is open blocks, as D2 sets), stop at the weekly cap, and a rejected one never returns. Tested.
6. The cleanups check flags old branches and drafts in one request; the weekly review shows actions proposed for auto, cleanups raised, and findings repeated on 3 or more days. No command deletes a branch or draft, and the list never names a repo's default branch or the factory's base branch, even when its tip can't be read (D3). The four code host operations work in the first adapter (fake HTTP), and a check whose operation is missing raises a flag. Tested.
7. roles/steward.md, roles/orchestrator.md and roles/lead.md describe their part once, in the PR that makes old text stale (type principle D2).
8. Generic: no vendor, tool or factory name; `secrets scan` and the genericity check pass; the whole suite passes (`python3 -m pytest -q` in nightshift-core/), output cited in each done report (type principle D5); an end-to-end test runs a steward day with a stale doc, a proposal, an auto proposal and a cleanup, and lists the files written: only steward-owned files, requests and intake proposals.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR. The steward only flags and proposes; the owner approves every loosening and does every deletion.

- Noise: too many flags or proposals. Mitigation: duplicate checks, weekly cap, one auto proposal per streak.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P10, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

None open. D1 is minor and settled.
