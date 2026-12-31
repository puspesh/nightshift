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
- **How the shared folder behaves (tested the same day, one container).** Creating a file that already exists with exclusive create is refused. A rename over an existing file is allowed and replaces it, so rename can't guard against overwrites. Hard links aren't supported. A reader that opened a file while it was being written got a partial file whose hash didn't match, so any file read during a save can be dirty unless it is checked.
- **Not tested here:** a real private GitHub repo (test 5), which only the repo home's final check needs; and how the shared folder behaves between two containers (whether exclusive create holds across them, and how soon one sees the other's new files). The design below doesn't depend on either: names never collide, and a late listing only shows an older good copy.

## Scope

- **The Beads adapter** (`adapters/task_store/beads/`), implementing every task_store operation in docs/adapters.md, with `home` as its option:
  - `project_files` (default): the database lives in a private folder on the lead's own disk, never in a repo. After each write the adapter saves a new generation into `factories/<name>/task-store/` (below).
  - `repo`: the database is pushed to `refs/dolt/data` in the repo named by `services.task_store.home`, after each write. Refused for a public repo.
- **No overwrite: every file is written once.** Each save is a new generation folder, `factories/<name>/task-store/gen/<seq>-L<lead number>-<nonce>/`, holding `backup.tgz`, `tasks.jsonl` and, written last, `manifest.json` with each file's size and sha256, the seq, the lead number, the database's head, the journal ids it covers and the time, plus a hash of the manifest itself. Files are written under a `.part` name and renamed once complete; nothing is ever renamed over an existing name, edited or deleted by the adapter. Old generations are kept; pruning is a later, owner-approved step.
- **No data loss: journal first.** Before each write, the adapter writes one journal file, `task-store/journal/<seq>-L<lead number>-<op id>.json`, with the whole operation, reads it back and checks its hash, and only then writes to Beads. A container that dies at any point is covered: before the journal file is complete, nothing was written; after it, restore replays it.
- **Restore picks the last good copy.** A fresh container lists `gen/`, takes the highest seq whose manifest and files all match their hashes, restores it, then replays every complete journal entry newer than it, skipping op ids already in the store. A cut-short or corrupt generation (wrong size or hash, missing manifest) is skipped and flagged, and the next older good one is used, so a bad copy is never restored.
- **No dirty reads.** Readers (the orchestrator, steward, reviewers, through the adapter's `list` and `get`, with no `bd` needed) read only `tasks.jsonl` from the newest generation whose manifest checks out, after checking its hash. A save in progress has no manifest yet, so it is invisible. Every read reports the generation it came from.
- **Two leads.** Each write checks the caller's lead number against agents.json first and is refused if stale. If an old lead still writes in the gap, its files carry its lower lead number in their names, so they never collide with the new lead's. Restore follows the highest lead number; any journal entry from a lower lead number that the winning generation lacks is never applied silently and never dropped: it is listed as a conflict for the lead and the orchestrator to decide. Each lead sets its role as the Beads actor.
- **The core side.** `tasks from-plan` and the other task commands go through the chosen store; the validator checks `home`; `/factory` raises a setup to-do to add Beads to the environment's setup script; `ns.py tasks migrate --to beads` copies a factory's task files into a Beads store, with a dry run.

## Out of scope

- Switching this project from task files to Beads. That is a `/factory` change the owner approves after this plan is built.
- Beads compaction (it can't be undone), Beads' own sync services and any shared server.

## Design

### Setup the adapter always uses

`bd init --stealth` in a folder outside every repo, metrics off, no remotes for the `project_files` home, the git email set to the project's `commit_author` noreply address, and a pinned Beads version from the type file. Tests run the real `bd`, pinned, and fail rather than skip when it can't be installed.

### Order with other running work

docs/adapters.md, docs/config.md, docs/cli.md, ns.py, validate.py and setup_todos.py are shared with running plans: whichever PR merges second merges the base in first, with trailers. The task files adapter is unchanged.

## Effects

No task makes an outside effect. The repo home is tested only against a local bare remote. Each task's code PR is `merge_code_pr`, merged on the auto rule once this plan is approved (R-10).

## Acceptance checks

Frozen for version 1 (P7). The owner's rule (31 Dec): no data loss, no overwrite, no dirty reads. Checks 3 to 6 test it, each case with its own test.

1. docs/adapters.md and docs/config.md describe the `home` option, the generation folders, the journal and the restore order once; the manifest validates; the validator refuses `home: repo` on a public repo or with no repo. Tested.
2. With `home: project_files`, against the real pinned `bd`: every operation works; a fresh copy restores ids, stages, labels, dependencies, comments, close reasons and history; `tasks.jsonl` serves `list` and `get` with no `bd`. Tested.
3. **No data loss, the lead dies at any point.** A test stops the lead at each step of a write and a save (before and during the journal file, after it, after the Beads write, during each generation file, before and after the manifest) and then restores in a fresh copy: every write whose journal file was complete is present exactly once, and no other write appears. Tested.
4. **No overwrite.** No adapter call renames over, edits or deletes an existing file in task-store/ (checked by listing names, sizes and hashes before and after every operation); an old lead and its replacement both writing produce separate files, restore follows the higher lead number, and the old lead's unapplied journal entries are listed as conflicts, none applied and none lost. Tested.
5. **No dirty reads.** A reader that runs during a save, at each step, gets either the previous good generation or the new one, never a mix, and says which; a generation with no manifest is never read. Tested.
6. **Bad or older copies.** A generation cut short, with a wrong hash, a missing file, a missing or corrupt manifest, or older than a newer good one is skipped and flagged, and restore falls back to the last good one. The shared folder's last-write-wins behaviour is covered by a test double of the folder that lets a later write replace an earlier one and shows a late listing: the checks above still hold on it. Tested.
7. With `home: repo`, against a local bare remote: push after each write and `bootstrap` in a fresh clone read the tasks back. Tested. The one check left for a real private repo is listed in the CHANGELOG entry as test 5, with the two-container check of the shared folder.
8. `tasks from-plan`, the steward's single-writer and plans-store checks, and `tasks migrate --to beads` (dry run and real) work with the Beads store; an end-to-end test runs a lead that writes, dies before its save, and a replacement lead that restores and carries on, while the orchestrator reads the view. No vendor address in any file; `bd init` never writes agent files; whole suite passes (`python3 -m pytest -q` in nightshift-core/), cited in each done report (type principle D5).

If any of checks 3 to 6 can't be met, the build stops there, the lead reports what failed, and task files stay the default.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR, and no factory uses Beads until the owner approves a switch. A store in project files is only files, and `tasks migrate` can be run back to task files.

- Project files keep no history and the last write wins. Mitigation: every file is written once under a name no other writer uses, readers check hashes, and the journal is written before Beads.
- Two containers see the shared folder differently (untested). Mitigation: nothing depends on exclusive create across containers, and a late listing only shows an older good generation; the two-container check runs with test 5.
- Generations pile up. The steward reports their count and size; pruning old ones is a later step the owner approves.
- Beads changes its commands. Mitigation: a pinned version, and the suite runs the real binary.
- A database grows past what a quick save allows. The test store was 3 MB on disk and 113 KB packed; the steward reports the snapshot size, and a large one becomes a proposal.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; the development type's principles D1 to D7. No exceptions.

## Open decisions

**O1, for the owner: where a Beads store lives by default.**
- A (recommended): in the factory's folder in project files, as tested. It needs no repo, works for public-repo and no-repo projects too, and keeps tasks out of git.
- B: in the project's private repo, as the spec says now, with project files only for projects without one.
- This changes the spec's rule that a project with no repo, or only a public one, uses task files. With A, those projects may use Beads too. Task files stay available everywhere, and this project stays on them until the owner switches it.

D1 and D2 are minor and settled.
