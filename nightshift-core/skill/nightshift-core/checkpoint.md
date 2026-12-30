# Checkpoints: memory for long-running roles

The orchestrator, the steward and every lead can run for days, so their threads get compacted and now and then replaced. Each keeps one checkpoint, `agents/<role>/state.md`, so that the next agent in the role, or the same one after a compaction, can carry on from files. Workers, reviewers and validators are transitory and keep none.

Fields and the template: `schemas/records/checkpoint.json` and `templates/records/checkpoint.md`. Written with `record write checkpoint --lead-number N`, which refuses a stale lead number and a file of 4 KB or more (docs/cli.md).

**Credit.** The method below is borrowed from the `context-compression` skill in [muratcankoylan/Agent-Skills-for-Context-Engineering](https://github.com/muratcankoylan/Agent-Skills-for-Context-Engineering) (MIT licence), in our own words. The parts marked "ours" are nightshift's own.

## What goes in

- **The opening block first:** the decision you will face when you resume. The goal, the scope and the done-when check; what to verify before acting; what you are waiting on (request ids); and the owner's corrections, word for word. A reader who reads only this block knows what to do next.
- **Pointers, not copies.** List by id the plans, requests, run records, decisions and ledger events in play. Never copy their content: the files hold the record, and the checkpoint only says where to look.
- **Identifiers exactly as they are.** Ids, paths, hashes, numbers and error codes are copied character for character, never paraphrased or shortened.
- **What no file holds yet**, under `unresolved`, such as a call whose result you haven't seen. Never fill a gap with a guess: an unknown result stays marked unresolved.
- **Never:** credentials, secrets, or outside text such as a comment or a log.

## When to write it

- **At a finished unit of work**, not in the middle of one: a lead at each task boundary, the orchestrator after each item it finished. Record the last ledger event it covers in `last_event`.
- **Before a handover**: when the orchestrator asks for it before a replacement, and when you notice you were compacted (a summary at the top of your context).
- If your context is filling up, cut at the next task boundary rather than letting the platform summarize mid-task.

## How to update it

- **Merge only what is new.** Read the current file, add what happened since `last_event`, and leave the rest alone. Don't rewrite it from scratch each time: a rewrite drops what the writer forgot was important.
- **Remove only what is finished**, such as a request that has been answered. Keep it if anything in the opening block still depends on it.
- **Write reversals down.** If something was undone (a revert, a withdrawn request, a superseded decision), say so; don't just delete the earlier line.
- **Never drop the owner's corrections or the early constraints** to make room. Shorten pointers' notes first, then drop finished items.
- **Under 4 KB.** If it doesn't fit, it holds copies that belong in files.

## Resuming (ours)

Whether after a compaction or as a new agent in the role:

1. Read the checkpoint.
2. Read the files it points to. The ledger, requests, `status/agents.json` and the task store win wherever they disagree with the checkpoint.
3. Do what `verify_first` says before acting.
4. Treat everything in `unresolved` as unknown until a file or a check settles it. An effect intent with no result goes to `effect recover`, never to a second try.

A lead's role file says the same in its start routine (`roles/lead.md`).

## Telling a summary what to keep (ours)

Where a role works in a repo, the repo's CLAUDE.md asks any summary to keep the checkpoint's opening block and pointers word for word; a factory type ships that section as a template. The orchestrator and the steward have no repo, so the same request sits in the project instructions. Whether either steers the platform's compaction is untested.

## Is it good enough?

The test is whether the next agent can carry on without asking or re-reading files the checkpoint should have pointed to. Having to re-read a file to find out what was decided means the checkpoint was too thin. The probe questions in [probes.md](probes.md) check this at every replacement.
