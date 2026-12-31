---
plan: beads
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Beads task store adapter (S8)

## Goal and why

Serves G1, stage 2 item S8, and the owner's 29 Dec decision to use Beads in v1, one per project. The core ships the task files adapter only. The spec put Beads in the project's repo, which needs a private repo and was waiting on test 5. On 31 Dec the owner expected the Beads store to live in the factory's folder in project files instead. A test the same day (below) shows that works, so this plan makes it the default and keeps the repo home as an option.

## What was tested (31 Dec, this cloud environment, Beads 1.5.1 from npm)

- **Factory-folder home works.** The lead runs Beads on its own container disk. After a write, `bd export` (a JSONL view) and a full `bd backup sync` (to local disk, then packed into one file) were saved into a project-files folder in 0.35 s. A fresh copy restored from the packed backup with all ids, statuses, labels, dependencies, comments, close reasons and the full change history (6 of 6 entries), and `bd ready` agreed. The JSONL view alone also restores ids, labels, dependencies, comments and close reasons, but **not the history** (1 entry left), so it is a read view, not the backup.
- **Beads can't write its database onto project files directly.** `bd backup sync` to the project-files mount failed: "operation not supported: error fsyncing directory" (the same limit as the 29 Dec `bd init` test). So the database stays on local disk and only packed files go to project files.
- **The repo home works against a local bare remote.** `bd dolt push` wrote `refs/dolt/data`, and `bd bootstrap` in a fresh clone read the 3 tasks back. It also created a git branch, `__dolt_remote_info__`, in the repo, so on a public repo it would publish the tasks.
- **Things to guard against.** `bd init` without `--stealth` writes AGENTS.md, CLAUDE.md and .claude, .codex and .cursor folders into the working folder. Each task's `owner` is taken from the git email, which here was a vendor address, so the adapter sets its own. Two copies of one database still settle a double claim by last write wins (29 Dec test), so one writer per store stays the rule.
- **How the shared folder behaves (tested the same day, one container).** Creating a file that already exists with exclusive create is refused. A rename over an existing file is allowed and replaces it, so rename can't guard against overwrites. Hard links aren't supported. A reader in the same container that opened a file while it was being written got a partial file whose hash didn't match, so a file read during a save can be dirty unless it is checked.
- **Not tested here:** a real private GitHub repo (test 5), which only the repo home's final check needs. The two-container test is under Design.

## Scope

- **The Beads adapter** (`adapters/task_store/beads/`), implementing every task_store operation in docs/adapters.md, with `home` as its option:
  - `project_files` (default): the database lives in a private folder on the lead's own disk, never in a repo. After each write the adapter saves a new generation into `factories/<name>/task-store/` (below).
  - `repo`: the database is pushed to `refs/dolt/data` in the repo named by `services.task_store.home`, after each write. Refused for a public repo.
- **How a write is made safe** is set out under Design, "One write, step by step". In short: every file is written once under a name no other writer uses; each write is journaled with everything replay needs before it reaches Beads; a write succeeds only once its generation is confirmed in the shared store; restore throws the local database away and rebuilds from the last good generation plus the journal entries it doesn't cover.
- **Readers** (the orchestrator, steward, reviewers, through the adapter's `list` and `get`, with no `bd` needed) read only `tasks.jsonl` from the newest good generation, by the order below, after checking its hash. Every read names the generation it came from.
- **The core side.** `tasks from-plan` and the other task commands go through the chosen store; the validator checks `home`; `/factory` raises a setup to-do to add Beads to the environment's setup script; `ns.py tasks migrate --to beads` copies a factory's task files into a Beads store, with a dry run.

## Out of scope

- Switching this project from task files to Beads. That is a `/factory` change the owner approves after this plan is built.
- Beads compaction (it can't be undone), Beads' own sync services and any shared server.

## Design

### Names and order

- A **generation** is `task-store/gen/L<lead number>-E<epoch>-S<seq>-<nonce>/` with `backup.tgz`, `tasks.jsonl` and, written last, `manifest.json`. A **journal entry** is `task-store/journal/L<lead number>-E<epoch>-S<seq>-<nonce>.json`.
- The **epoch** is new on every restore (the restore's time and a random part), so a lead that restores in a new container never reuses a seq, even when its listing is late.
- **One order everywhere**, for restore and for readers: lead number first, then epoch, then seq. A generation from a lower lead number is never used once one from a higher lead number exists.
- **Epoch order** comes from the generation each restore started from, not from a container's clock: every manifest names its parent generation, so the epochs of one lead form one line.
- **Coverage.** A manifest lists, for its own (lead number, epoch) line, the highest seq it covers, and its parent; a generation saved right after a restore also lists `replayed`: the parent's line and the highest seq of it that the restore replayed. An entry counts as covered when the manifest's own line covers it or any manifest in its chain of parents lists it as covered or replayed. Restore replays only the complete journal entries on the restored generation's own line with a seq above what it covers, in order. **Every other uncovered entry, from any lead or epoch, is a conflict: listed, never replayed** (see Restore). "Own line" means the restored generation's (lead number, epoch) only, never the whole chain of parents. So a late entry can never be applied over newer work.
- **Gaps.** Replay goes in seq order and stops at the first missing seq or the first entry whose base doesn't match the task's current version. That entry and every later one on the line are listed as conflicts: never applied and never dropped.

### One write, step by step

1. Take the local write lock (a lock file on the container's own disk), so a lead and its subagents write one at a time.
2. Check the caller's lead number against agents.json.
3. Build the journal entry with everything replay needs to give the same result: the operation, the task id (for a create, chosen before the write with `bd create --id` from the plan's task id, so a replay makes the same id), the actor, the time, and the **base**: the version of the task the caller read before deciding to write (the generation and seq of the task's last change). A write applies only if the task is still at its base; otherwise it is refused with "changed since you read it", and the caller re-reads. So a write repeated after a crash, whose first try was replayed, is refused rather than done twice, while a real second change (a task back to build and then to review again, the same comment added twice on purpose) reads the newer version and goes through. Nothing is dropped silently: a refusal is an answer to the caller. A create is recognised by its fixed id.
4. Write it under a `.part` name, rename it into place, read it back and check its hash.
5. Check the lead number again. If the lead was replaced in the meantime, stop: the entry stays in the journal and the caller is told "handed over, not confirmed: read again from the new lead". If the new lead's restore hasn't saved yet, that restore may still replay the entry, since it can't be told from one whose lead died before the Beads write; once the new lead has saved, the entry is off its line and is listed as a conflict. Either way the version rule makes the caller's repeat safe: it applies once, or is refused as "changed since you read it". Steps 2 and 5 read agents.json from the same folder, so a just-replaced lead can pass both for the few seconds a file takes to arrive; its entries are then off the new lead's line too, so the same rule covers it.
6. Write to Beads.
7. Save a new generation: files under `.part` names renamed into place, `manifest.json` last with each file's size and sha256 and a hash of itself. A manifest that fails its hash is "not there yet", never an error.
8. **Close, then wait.** Every file is closed before it counts. The adapter then waits as O2 decides (15 seconds by default, or until another container confirms it under option b) before it returns success and any new id. A caller never gets an id for a write that hasn't been saved and waited on.
9. Every save by the current lead, and the steward's daily check, list every complete journal entry that is off the current line and covered by no generation, as conflicts for the lead and the orchestrator to decide, never applied or dropped silently.

### Restore

On every start, also in the same container, the local database is thrown away and rebuilt: take the newest generation by the order above whose manifest and files check out, restore it, check the result (the database head equals the manifest's and the export equals its tasks.jsonl), and fall back to the next older good one if not; then replay the uncovered entries on that generation's own line, in order, stopping at the first gap or base mismatch (see Gaps); list every other uncovered entry as a conflict, never replaying it; then save a new generation in a new epoch whose parent is the restored one, with `replayed` naming the highest seq it replayed. A bad or older copy is skipped and flagged, never restored. History in Beads holds for saved generations; replayed writes get new times in Beads' own history, and the journal keeps their first times.

### Other writers

- **The orchestrator at a factory's end** (`tasks close --end-change`, PR 188) and `tasks migrate` write only once the lead has ended or before one starts: the orchestrator raises the lead number (`agents raise-lead`), restores in a new epoch, and writes through the same steps under that number.
- Two calls in one container (a lead and its subagent) are serialized by the local write lock.

### What the two-container test showed

research/tests/beads-two-container/ (31 Dec, 04:38 to 04:51 UTC, made-up data): one container wrote 159 files over 12 minutes, another read the folder every half second.

- **A closed file reached the other container 1.2 to 6.7 seconds after it was closed** (median 3.7 s), whatever its size (200 bytes to 8 MB).
- **Never half-written, never out of order.** All 159 files were complete and matched their hashes the first time the reader saw them, including 8 MB files written slowly in parts, and no second file of a pair was seen before its first. No read errors.
- **A file still open isn't shared.** The writer's own log, open for the whole run, and the reader's log were not visible from other containers until closed. So every journal entry and every generation file must be its own file, closed before it counts.
- **Not tested: a writer killed right after a write.** The folder sends a file on after it is closed, in the background, and nothing in a container can see when that has finished. So a write can be lost if the container is reclaimed in the seconds after a write, before the file has gone. This plan does not claim that case.

What it means for the owner's rule:
- **No overwrite and no dirty reads: met** by the design (files written once under unique names; readers check the manifest's hashes, and files arrive whole).
- **No data loss: met except in one window.** For a few seconds after each write (6.7 s at most in one 12-minute test of 159 files) a write lives only in the writer's container. By the same reasoning, task files, which this project uses today, have the same window, since they are files in the same folder (reasoning, not tested: no task file write was tested).
- **Choices for that window**, for the owner (O2), if O1 picks the factory folder: (a) each write waits 15 seconds before it reports success; this narrows the window and doesn't close it (15 s is about twice the slowest of 159 files in one 12-minute test), and costs 15 seconds on every write, or one wait per batch where a command saves once for many tasks, such as `tasks from-plan`; (b) each write reports success only once a second running session (the orchestrator or the steward) has read the generation back from its own container; this closes the window for confirmed writes, but every write waits seconds to minutes and needs that session to be running; when none confirms within 2 minutes, the write is reported "saved, not confirmed", the lead is told, and the steward confirms it on its next run.

### Setup the adapter always uses

`bd init --stealth` in a folder outside every repo, metrics off, no remotes for the `project_files` home, the git email set to the project's `commit_author` noreply address, and a pinned Beads version from the type file. Tests run the real `bd`, pinned, and fail rather than skip when it can't be installed.

Tests need `bd`, so the owner's setup step (adding the pinned Beads to the cloud environment's setup script) comes before T2 merges; until then T2's tests would fail every other task's suite. T2's PR says so, and the lead raises it as a to-do when T2 starts.

Journal entries and generations are never pruned in this plan. A later pruning step, which the owner approves, must never remove a journal entry that some kept generation doesn't cover.

### Order with other running work

docs/adapters.md, docs/config.md, docs/cli.md, ns.py, validate.py and setup_todos.py are shared with running plans: whichever PR merges second merges the base in first, with trailers. The task files adapter is unchanged.

## Effects

No task makes an outside effect. The repo home is tested only against a local bare remote. Each task's code PR is `merge_code_pr`, merged on the auto rule once this plan is approved (R-10).

## Acceptance checks

Frozen for version 1 (P7). The owner's rule (31 Dec): no data loss, no overwrite, no dirty reads. Checks 3 to 7 test it, each case with its own test; the one window the folder leaves is stated, not claimed away.

1. docs/adapters.md and docs/config.md describe the `home` option, names and order, coverage, the write steps, restore and the other writers once; the manifest validates; the validator refuses `home: repo` on a public repo or with no repo. Tested.
2. With `home: project_files`, against the real pinned `bd`: every operation works; a fresh copy restores ids, stages, labels, dependencies, comments and close reasons, and history for saved generations; the restored database is checked against its manifest; `tasks.jsonl` serves `list` and `get` with no `bd`. Tested.
3. **The lead dies at any step.** A test stops the lead at each step (before, during and after the journal file; after the Beads write; during each generation file; before and after the manifest; during the wait) and restores in a fresh copy: every write whose journal file was complete is present exactly once, with the same task id, and no other write appears; a create repeated after the crash is recognised by its fixed id and not done twice; an update repeated after its first try was replayed is refused as "changed since you read it", not applied twice; a task moved to review, back to build and to review again gets all three writes, none dropped. A line with a missing seq, or an entry whose base no longer matches at replay, stops the replay there: that entry and every later one are listed as conflicts, none applied and none dropped. A restart in the same container throws the local database away. Tested.
4. **No overwrite.** No adapter call renames over, edits or deletes an existing file in task-store/ (names, sizes and hashes listed before and after every operation). Tested.
5. **Two leads, one order.** An old lead that keeps writing after it was replaced, even to a higher seq, is never used once the new lead's generation exists; the lead number is checked again after the journal write; the old lead's uncovered entries are listed as conflicts by the next save and the steward's daily check, none applied and none lost. A lead restoring with a late listing starts a new epoch and never reuses a seq. A late journal entry off the restored generation's line (an older epoch of the same lead, or a lower lead's entry that arrives after the new lead's first save, or one the old lead left at step 5 after the new lead's first save) is never replayed over newer work: it is listed as a conflict on the next save and by the steward. Entries a restore did replay are recorded in its generation's `replayed` and are never listed as conflicts later. Tested.
6. **No dirty reads.** A reader during a save, at each step, gets the previous good generation or the new one, never a mix, and names it; a manifest that fails its hash is "not there yet". Tested.
7. **Bad or older copies.** A generation cut short, with a wrong hash, a missing file, a missing or corrupt manifest, or failing its post-restore check is skipped and flagged, and restore falls back to the last good one. A test double of the folder, built from the two-container results (late arrival up to 10 s, files whole on arrival, open files invisible, rename replaces), runs checks 3 to 6 again. Tested.
8. **Other writers.** The orchestrator's end-of-factory close and `tasks migrate` write only under a raised lead number in a new epoch; two calls in one container are serialized by the local lock. Tested.
9. With `home: repo`, against a local bare remote: push after each write and `bootstrap` in a fresh clone read the tasks back. Tested. The CHANGELOG entry names test 5 (a real private repo) as the check left.
10. `tasks from-plan`, the steward's single-writer and plans-store checks, and `tasks migrate --to beads` (dry run and real) work with the Beads store; an end-to-end test runs a lead that writes, dies before its save, and a replacement lead that restores and carries on while the orchestrator reads the view. No vendor address in any file; `bd init` never writes agent files; whole suite passes (`python3 -m pytest -q` in nightshift-core/), cited in each done report (type principle D5).

If any of checks 3 to 7 can't be met, the build stops there, the lead reports what failed, and task files stay the default.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR, and no factory uses Beads until the owner approves a switch. A store in project files is only files, and `tasks migrate` can be run back to task files.

- Project files keep no history and the last write wins. Mitigation: every file is written once under a name no other writer uses, readers check hashes, and the journal is written before Beads.
- A write can be lost if the container is reclaimed in the seconds after it (above). Mitigation: the choice the owner makes in O2; the journal and generations are separate closed files. By the same reasoning, not tested, task files carry the same window today.
- Generations pile up. The steward reports their count and size; pruning old ones is a later step the owner approves.
- Beads changes its commands. Mitigation: a pinned version, and the suite runs the real binary.
- A database grows past what a quick save allows. The test store was 3 MB on disk and 113 KB packed; the steward reports the snapshot size, and a large one becomes a proposal.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

**O1, for the owner: where Beads lives, and how many stores.** Two parts, both changing earlier decisions:
- **Where:** in each factory's folder in project files, not in a repo. It needs no repo, works for public-repo and no-repo projects, and keeps tasks out of git. This changes the spec's rule that a project with no repo, or only a public one, uses task files.
- **How many:** one store per factory, written only by that factory's lead, instead of one store per project with a label per factory (the owner's 29 Dec decision). With one writer per store, this is the only shape that can meet the no-loss rule, because two leads can't both save one database. Links between factories then go through the orchestrator by task id, as cross-factory links already do (docs/adapters.md, task_store `link`), and the overall view is the control page reading every factory's tasks.jsonl.
- The other options are the repo home (B: one store per project in the private repo, the spec as it is now, for private repos only) or staying on task files (C). Task files stay available everywhere, and this project stays on them until the owner switches it.

**O2, for the owner, if O1 is the factory folder: the few seconds after each write** before the shared folder has it (see "What the two-container test showed"):
- (a) Wait 15 seconds per write before reporting success (recommended for now). Cost: 15 seconds on every write, or one wait per batch. It narrows the window and doesn't close it.
- (b) Report success only once a second running session has read the save back. Cost: every write waits seconds to minutes and needs the orchestrator or steward running; with no confirmation in 2 minutes the write is "saved, not confirmed" until the steward confirms it. It closes the window for confirmed writes.

D1 and D2 are minor and settled.
