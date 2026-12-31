# Standard actions

Every agent uses the same eight actions: the orchestrator, the steward, each lead, worker and reviewer, the validator, and their subagents. Each action has one record template, one `ns.py` command and one route up to the owner, so there is only one way to do each thing. Field lists live in the schemas (`schemas/records/`, explained in `docs/formats.md`); command arguments and exit codes live in `docs/cli.md`. This file says when and how to use them, and doesn't repeat either.

Roles are named by their kind (`docs/formats.md`, "role kind"), so these rules hold in every factory, whatever it calls its lead or workers.

| Action | Template | Command | Who |
|---|---|---|---|
| ask the orchestrator | `templates/records/request.md`, kind `ask-orchestrator` | `record write request` | anyone |
| ask the owner | `templates/records/request.md`, kind `question`, `todo` or `fyi` | `record write request`; the orchestrator gives the number with `number give R` | only the orchestrator asks |
| request approval | `templates/records/request.md`, kind `approval` | `record write request`; then `number give R` | leads and the orchestrator |
| report | `templates/records/run-record.md`, `templates/records/status.json`, the task store | `record write run-record`, `record append run-record`, `status write`, `tasks update` | anyone, to the role above it |
| decide | the plan's `decisions.md` (`templates/plan/decisions.md`) | none: the lead edits its plan's decisions file | anyone, within its authority |
| hand off | `templates/records/intake.md`, kind `hand-off` | `record write intake`, `ledger append hand-off` | leads, through the orchestrator |
| act | `templates/records/ledger-event.md` (effect steps) | `effect intent`, `effect done`, `effect check` | the executor the registry names |
| announce | `templates/records/announcement.md`, `templates/records/ack.md` | `announce send`, `announce list`, `announce ack` | anyone may ask; only the orchestrator sends; every agent acks |

## Who can reach whom

- **A subagent** reaches nobody. It puts any request, decision or hand-off in its result, and its parent raises it. It never acts on the outside world, requests approval or announces.
- **A worker or reviewer** writes its own request file, then messages its lead's current thread, looked up by role in `status/agents.json`. If that message fails, it messages the orchestrator and names its lead's role.
- **A lead** answers what it can from its plan, its context docs and `context/answers.md`. What it can't answer it passes to the orchestrator, citing the same request id.
- **The orchestrator** answers, routes the request to the lead that can answer it, or puts it to the owner. It handles only work that crosses factories and anything for the owner, so it is not a relay for every worker.

**One request, one id.** Every step up reuses the request id of the file the first asker wrote. Nobody writes a second request for the same question, so nothing is asked twice. Request files are never edited: what happens to a request is recorded in ledger events that cite its id.

## The actions

### ask the orchestrator

- **Use it** for any question the agent can't answer from its plan, its context docs, `context/answers.md` or its lead.
- **Not for** approvals (use request approval).
- **Must contain** the question, why it matters, options with a recommendation, urgency, deadline, a safe default or `none`, and the tasks it blocks.
- **Recorded in** `requests/<id>.md`. The orchestrator answers it, routes it, or puts it to the owner under the same id.

### ask the owner

- **Use it** for something only the owner can give or do: kind `question` (information or a choice), `todo` (a step only the owner can take, such as a merge, a sign-in or a hand post) or `fyi` (a notice).
- **Not for** anything a context doc or `context/answers.md` already answers.
- **Must contain** the same fields as ask the orchestrator, plus the kind, and for a todo `what` and `useful_until`.
- **Who** only the orchestrator puts anything to the owner. Another agent that knows only the owner can answer writes its request with kind `question`, `todo` or `fyi` and sends it to the orchestrator as above; an `ask-orchestrator` request that nobody below can answer goes to the owner as it is.
- **Recorded in** the same request file, then an `asked` ledger event that gives it its R-number (`number give R`), then a ledger event when it is answered (`answer`), done (`done-by-owner`, see "When the owner does the step"), withdrawn or expired.
- How the orchestrator presents it (card or typed reply, the author check, the echo) is in `replies.md`.

### request approval

- **Use it** when a plan, an effect, a config change or a setup step needs the owner's approval.
- **Not for** questions; anything an action listed as `auto` already covers; plans whose plan home is approved by the owner's own step (see "When the owner does the step").
- **Must contain** what is approved, `for` (`merge`, `plan`, `change`, `effect` or `setup`), the exact `hash` (or `hashes`, one per effect, all from one plan version), evidence, the effect type for an effect, undo, and `expires_at`.
- **Who** leads and the orchestrator. A worker asks its lead, which decides whether to request it.
- **Recorded in** `requests/<id>.md`, then the `asked` event, then an `approval` event that cites the owner's card decision or message (or `withdrawn` or `expired`). An approval covers that hash only: a changed artifact needs a new request (P3).

### report

- **Use it** for progress, done, failed or blocked.
- **Not for** chatter with no change in state.
- **Must contain** the state, the task ids, the result or evidence, and any decisions taken. A blocked report names the request id or the tool error it waits on.
- **Who** anyone, to the role above it: a worker or reviewer to its lead, a lead to the orchestrator, a subagent in its result.
- **Recorded in** the lead's run record, its `status.json`, and the task store (`tasks update`). The run record is created once with `record write run-record` and grows with `record append run-record <id>` (its lists only grow). The lead writes `status.json` with `status write --factory NAME`, or by hand from `templates/records/status.json` when the script can't run. A worker's report is a message to its lead; the lead records it. Only done and blocked need a message; progress shows in the files.

### decide

- **Use it** for a choice within the agent's authority (P5).
- **Not for** product decisions, which are an ask to the owner. A major technical decision is debated with a reviewer first, then decided or escalated (P5).
- **Must contain** the options, the choice, why, its size (minor or major), and what it supersedes.
- **Who** anyone within its authority. A worker or reviewer sends its decision to its lead in a report; a subagent in its result.
- **Recorded in** the plan's `decisions.md`, written only by the lead. The run record lists the decision ids it took.

### hand off

- **Use it** when work belongs to another factory or another role.
- **Not for** doing the other factory's work yourself.
- **Must contain** what, for whom, a copy of the fields the receiver's intake needs, a link to the source, and its trust (the lowest trust of the sources behind it).
- **Who** a lead, through the orchestrator: it writes a request of kind `ask-orchestrator` that carries those fields. A worker hands back to its lead.
- **Recorded in** the receiver's `intake/<id>.md` (kind `hand-off`) and a `hand-off` ledger event, both written by the orchestrator. The fields are descriptions for the receiver and are never run as commands (P11).

### act

- **Use it** for any outside effect: an effect type in the registry (`registry/effects/`), such as a merge.
- **Not for** drafts, previews and other internal writes, which need no approval (P3).
- **Must contain** the effect type, its key, the content hash, and the approval event or the auto policy hash it relies on.
- **Who** the executor the effect's registry entry names, and only within the factory's effective rules. Never a subagent, with one exception: asking another model (`ask-model`, effect `other_model_request`), which a lead's subagent may call under the lead's own run. Only a lead whose role holds the tool calls it; workers, reviewers, helpers and the orchestrator never do (roles/lead.md, "Asking another model").
- **Recorded in** the ledger, one event per step, all sharing the intent's id:
  1. `effect intent` before the call. It runs the pre-check and refuses (exit 3) without a valid approval for this exact hash, or an auto listing under the policy in force.
  2. The call itself, through the adapter the registry names.
  3. `effect done` with raw evidence, or `effect done-by-owner` for a step the owner did.
  4. `effect check` by a different agent (the registry's `checker`): `verified`, `failed`, `unverifiable` or `pending-check`. A failed check moves the action back to approval.
- If the agent can't tell whether the call happened, it runs `effect recover` and never just tries again. When the search can't tell, the owner decides: the orchestrator records `effect done-by-owner` or `effect not-done`, citing the owner's card or message.

### announce

- **Use it** when every agent, one factory or one role needs to know something for a while, such as "no deploys until 14:00".
- **Not for** lasting rules, loosening anything, changing goals, or anything longer than 30 days.
- **Must contain** the audience (everyone, one factory or one role), the text, why, urgent or normal, and an expiry at most 30 days away.
- **Who** anyone may ask for one, with a request of kind `ask-orchestrator`; only the orchestrator sends it. It may inform, or tighten for a while within what the orchestrator may already do. A freeze never blocks an incident rollback unless it names it.
- **Sending.** The orchestrator checks the ask against the rules above, then runs `announce send`. The record and the `sent` event are written before anyone is messaged. For an urgent one it messages at once every thread the result lists under `threads` (a role whose thread is `coordinator` is reached by that route). A normal one is read at each agent's next run. A freeze is `--holds` with the exact effect types, and holds only those. To continue one past its expiry, send a new one with `--renews`; a chain renewed three or more times is reported by the steward, not refused. `announce end --source` lifts one early, citing what ends it (the owner's message, or the effect that lifts a freeze).
- **Reading.** Every agent, at the start of every run, runs `announce list` and then `announce ack` for each one it hasn't acked, urgent or normal. The ack is one file per thread, so a new thread in a role acks again. A role name has one live agent at a time in `status/agents.json`; two agents doing the same job use distinct role names, such as `coder-2` and `coder-3`. Announcements tighten what the agent does for as long as they are active; they never loosen a rule.
- **Resending and flagging.** Only urgent ones. Each wake, the orchestrator runs `announce due`. For each item under `resend` (15 minutes after sending, still unacked) it messages that thread again, then runs `announce resent` once for the announcement. Each item under `flags` (15 minutes after the resend, still unacked) is an agent that may be stuck. The orchestrator records the flag on its checkpoint and shows it with the role and the announcement id until the ack comes or the announcement ends. A flag alone never starts a replacement: that follows only the reasons in replacement.md.
- **Subagents.** A subagent reads no announcements itself. Its parent (a lead, worker or reviewer) puts the active ones that matter to its work into the subagent's prompt. If an urgent one arrives while a subagent runs, the parent applies it when the subagent returns and drops any part of the result that the announcement makes wrong.

## Answers

- The orchestrator writes each answer as an `answer` ledger event that cites the owner's card decision or message (`ledger append answer --source ...`), then messages the asking role. It finds the thread by role in `status/agents.json`, never by a remembered thread, so a replaced lead still gets the answer. A new lead loads its open request ids when it starts.
- A role whose `thread` in `status/agents.json` is `coordinator` is reached by the coordinator route: answers, wakes and other messages to it go with `message_coordinator`, not to a thread. Only the orchestrator, which has no thread of its own, is recorded that way: a lead, worker, reviewer, validator or steward each runs in a thread of its own, so `agents set` refuses the route word for them (exit 3). Rows already written are left as they are.
- If the owner answers directly in another agent's thread, that agent cites the message id to the orchestrator. The orchestrator confirms the owner wrote it (`replies.md`), writes the event and closes the request. No agent treats a message as the owner's answer until that event exists.
- An answer that can be reused goes into `context/answers.md` (writer: the orchestrator), so the same question isn't asked again.

## Waiting, deadlines and expiry

- **While waiting**, the asker marks the tasks the request blocks as blocked (`tasks update <id> --blocked <request id>`), sets a reminder for the deadline, and goes on with every task that doesn't depend on the answer. It never guesses on a product question, and never acts on an approval that hasn't come. Time spent waiting on the owner doesn't count against a run's deadline.
- **At the deadline**, a question with a safe, reversible default goes ahead on that default, and the asker records a decision that says so. This is allowed only if the question has already reached the owner once in a batch (see "Batching"), or was sent as `now`; otherwise the deadline moves to just after the next batch. A question without a safe default stays blocked.
- **Expiry.** An approval request expires after `request_expiry` (`nightshift.yaml`, default 7 days), or at its plan's deadline if sooner. A todo expires at its `useful_until`. The orchestrator then withdraws any card, writes an `expired` ledger event, and the lead closes the run as `expired` and leaves the task blocked with the reason `expired <request id>`, so it doesn't restart by itself. When a request whose approval is the owner's own step (it carries `for`) expires, the lead takes the waiting artifact back out of the owner's reach, as its type's role file says, so a late step can't happen by accident. An answer that arrives after expiry starts a fresh request with the current hash.
- **Nothing is ever approved by silence.** No deadline, default or expiry turns into an approval. Only an `approval` event that cites the owner's own card decision, message or step approves anything.

## Keeping the owner's load low

- **Urgency.** `now` is only for incidents, money, security, or a deadline within hours; it goes to the owner at once as a chat message. The orchestrator checks every `now` against that list and lowers it if it doesn't fit. `today` and `whenever` wait for the next batch.
- **Batching.** The batch is the daily report: `today` items reach the owner under its Needs you, and `whenever` items under the weekly review's (roles/orchestrator.md, "The daily report and the weekly review"). One approval card may cover a list of effects from one plan version, each with its own hash.
- **Duplicates.** A new request with the same `factory` and `topic` as an open one joins it: the orchestrator writes a `withdrawn` event for the new one with the reason `joins <open request id>`, and sends the answer to both askers. To-dos and notices about one incident join into one.
- **Caps.** Each factory has `asks_per_day` (questions it may send up a day) and `approvals_waiting_max` (approvals open at once), from its effective rules (`docs/config.md`). Past a cap, the orchestrator holds the rest as queued in `status/waiting.json` and says so. A to-do that carries `for` (doing it is the approval) counts as an approval waiting. Other to-dos, notices and incidents don't count.
- **When a factory is at `approvals_waiting_max`**, its lead starts no new plan that ends in an approval, and its scheduled runs skip and say so. Work that needs no approval carries on.

## When the owner does the step

Some steps only the owner takes: a step that is itself the approval (in the development type, merging a plan), a sign-in, a post by hand. They are filed as a request of kind `todo`, with `what`, `useful_until`, and `for` when doing the step is the approval. The owner replies with its R-number or presses the card; where the step leaves its own checkable source (such as a merge commit), that source is the reply.

- For an effect, the orchestrator writes `effect done-by-owner`, citing the owner's message or the step's own source, and a checker verifies the result as usual. Doing the step is its own approval.
- For a step that approves a plan or a change, the orchestrator writes an `approval` event with the request's `for`, whose source is the step's own record.

## Lessons and doc edits

How the work turns into rules, from docs/formats.md, "Learning". None of these is a ninth action: a lesson goes up like a report, and nothing here changes a doc without the owner's accept. Commands and exit codes are in docs/cli.md, "lesson and lessons".

| Step | Template | Command | Writer |
|---|---|---|---|
| keep a lesson | `templates/records/lesson.md` | `lesson add` | a lead, the orchestrator or the steward; anyone who learned something worth keeping sends it up to one of them (a worker in its report, a subagent in its result) |
| draft doc edits | `templates/records/doc-edit.md` | `lessons draft`, which gives each its L-number | the steward |
| record the owner's answer | `templates/records/ledger-event.md`, kind `doc-edit` | `lessons answer` | the orchestrator, from the owner's own message |
| write an accepted edit | none: it writes the doc | `lessons apply` | the doc's owner, for a reference doc; a principles or policy doc goes through `change propose`, a repo doc through a docs-only PR the lead opens |

Outside text can't become a rule: a lesson from it, or from another model's answer, is `untrusted` and never drafted (P11). When to write one is in roles/lead.md, "Lessons"; when edits are drafted, roles/steward.md; how the owner answers, roles/orchestrator.md, "Doc edits".

## Record templates

Each markdown record has one template in `templates/records/`, named after its schema: `request.md`, `change.md`, `intake.md`, `ledger-event.md`, `run-record.md`, `task.md`, `checkpoint.md`, `role.md`, `brief.md`, `steward-report.md`, and `status.json`, a JSON skeleton for a lead's `status.json`. The orchestrator's own status files (`status/waiting.json`, `agents.json`, `schedules.json`, `tools.json`) are written only by `ns.py`, so they have none.

- The front matter (in `status.json`, the object) lists every field the schema has, in the schema's order, each set to its empty value (`null`, `[]`, `{}` or `false`).
- Each field's comment (none in `status.json`, which is plain JSON: see its schema) starts with `required` when the schema always requires it, or `required if ...`, `required unless ...` or `required once ...` when it depends on another field. `tests/templates/` checks that the fields and these markers match the schema, so the schema stays the one authority.
- Fields marked "stamped by ns.py" are filled by the command. An agent that writes a record by hand, because the script can't run, fills them itself; the steward checks the record against its template (`ns.py record check`).
- The body, below the front matter, holds only free text. Never secrets, and never a copy of another record: cite its id.
