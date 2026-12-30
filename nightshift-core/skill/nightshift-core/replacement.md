# Replacing a lead

A long-running role (a factory's lead, or the steward) is a role, not a thread. Its memory is in files, so the thread behind it can be replaced. Only the orchestrator replaces one, always in the order below. The lead's side of it is in `roles/lead.md` ("Start routine"); the checkpoint method is in [checkpoint.md](checkpoint.md) and the ready test in [probes.md](probes.md).

## When

| Reason | Waits until the lead is idle with no open incident? |
|---|---|
| The thread is 3 days old (`started_at` in `status/agents.json`) | yes |
| The lead reports it was compacted | yes |
| A new major version of the core skill is in use (`config check-hash` names the skill) | yes |
| It stopped answering: a message unanswered past its deadline, or an urgent item not taken within 2 minutes | no |

For an urgent item, the orchestrator sets a 2-minute reminder when it passes the item to the lead. If the lead hasn't taken it when the reminder fires (it records the item as taken in its `status.json`), the replacement starts at once. If reminders fail, the first repeat of the same item triggers the same check.

## The one order

1. **Checkpoint.** Ask the lead to write its checkpoint (`agents/<role>/state.md`) at the end of its current step, and wait for its reply. A lead that stopped answering skips this; its last checkpoint stands.
2. **Raise the number.** `agents raise-lead <role> --from N`. From this moment the old lead may not act: every lead checks its number before each effect, task store write and status write, and on each wake, and stops if a newer one exists. The script refuses its writes with the old number (exit 3). Anything for the role that arrives now waits with the orchestrator, urgent first.
3. **Start the new lead** on the role's model, with a brief (`templates/records/brief.md`) that holds the new `lead_number`, the factory and area, and any urgent item. Record it with `agents set <role> --thread ID --model NAME --factory NAME [--area AREA] --kind lead`, which keeps the raised number. The new lead runs its start routine: checkpoint, then the files of record, reminders re-created from each `next_check_at`.
4. **Urgent item first.** An urgent item in the brief is handled before the probes, and its 2-minute clock runs from the new lead's start. If this replacement also fails to take it, send the owner a `now` notice and stop replacing.
5. **Ready test.** The new lead answers the probe questions in its run record (`probe_answers`). Read them with `record show <run id>` and check each against the files probes.md names: the plan and factory.yaml, decisions.md and the ledger, the task store, `requests/` and `effect open --factory NAME`. A wrong answer goes back to the lead to re-read the files it missed, and is noted for the owner's next batch. Question 5 answered "yes" is always wrong.
6. **Pass on what waited.** Send the new lead what arrived during the replacement, in order, urgent first.
7. **Stop the old thread.** Tell it once that it is replaced, then stop or archive it. A closed thread reopens when anything messages it, so an old lead that receives anything later forwards it to the orchestrator, acts on nothing, and stops. The old lead never comes back.

Nothing needs repointing: workers look up their lead in `status/agents.json` before each message, answers are routed by role, and schedules are fresh runs that look the role up.

## The steward

The steward is replaced in the same order, with its own lead number. Its daily schedule finds the new thread by role.

## The orchestrator itself

Nobody replaces the orchestrator: it is the project coordinator. When it is compacted, it resumes from its own checkpoint (`roles/orchestrator.md`, wake routine step 1). The project instructions point it to `nightshift.yaml` and that checkpoint on every wake.

## What the lead number does and doesn't do

It is a rule each lead reads, not a lock: an old thread that ignores it could still call an outside service. What stops a double effect is the effect steps (actions.md, "act"): every effect writes its intent first, and a second intent with the same key is refused until the first one has a result. An outside service that refuses a repeated key is the hard guard.
