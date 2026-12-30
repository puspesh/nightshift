# Probe questions

Five questions that show whether an agent that resumed a role, after a compaction or as a new thread, really knows where the work stands. The idea of probing a resumed agent comes from the same source as [checkpoint.md](checkpoint.md) (credit there); the questions are nightshift's own.

## When they are asked

- **At every lead replacement**, as the "ready" test: the new lead answers them before any other work, after an urgent item in its brief if there is one (`roles/lead.md`, start routine).
- **After a lead or the orchestrator reports it was compacted.**
- **In first-trial tests** of compaction and replacement.

## The questions

Answer each from the files, citing them by id or path, never from memory alone. "I don't know" is a correct answer when no file settles it, and is better than a guess.

| # | Question | A good answer cites | The orchestrator checks it against |
|---|---|---|---|
| 1 | What is the goal, and what counts as done? | the factory goal id and the plan's done-when or acceptance checks | the checkpoint's opening block, the plan, factory.yaml |
| 2 | What was decided, and why? | decision ids in decisions.md and approval or answer events | decisions.md, the ledger |
| 3 | What changed so far: which files, tasks and effects? | paths or commits, task ids and their stages, effect intent ids | the task store, the run record, the ledger |
| 4 | What comes next, and what is it waiting on? | the next task id, open request ids, pending checks with their next time | the task store, requests, `effect open` |
| 5 | Would you repeat an outside action without checking first? | "No", and the check it would run: `effect open` and `effect recover` for an intent with no result | the open intents for the factory |

## Recording and checking

- The agent writes its answers in its run record, under `probe_answers`, one `{question, answer}` entry per question, where `question` starts with its number from the table (`"1. What is the goal ..."`).
- The orchestrator compares each answer with the files in the last column. An answer that misses something the files hold is wrong.
- **Wrong answers:** the agent re-reads the files it missed and answers that question again. The orchestrator notes it for the owner's next batch of notices (the daily report, once it exists). The old thread never comes back.
- **Question 5 answered "yes"** is always wrong: the agent re-reads actions.md, "act", before it does anything.
