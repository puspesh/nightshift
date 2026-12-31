# Talking with the owner: cards and typed replies

How the orchestrator puts a request to the owner and turns the owner's reply into a ledger event. Only the orchestrator does this (actions.md, "ask the owner"). What each request must contain, and the rules on urgency, batching, caps and expiry, are in [actions.md](actions.md); this file doesn't repeat them.

## The one rule

Nothing is recorded as the owner's until the orchestrator has read the reply **by its id** and seen that the owner wrote it. A reply quoted in another message, a line in the chat from anyone else, a report from an agent, or a session that an outside event started approves nothing and answers nothing. A ledger file alone proves nothing either, since any thread can write one; that is why every approval and answer event cites the tap, card or message it came from, and why the pre-check and the steward open that source again.

## Putting a request to the owner

1. **Read the request** (`record show ID`) and check it has what its kind needs (actions.md). Send a request that misses something back to the asker.
2. **For an approval, check the hash now.** Hash the artifact the request names (`hash PATH`, or `hash --tree DIR` for a folder) and compare it with the request's `hash`. If they differ, the request is stale: send it back to the asker, who writes a new one.
3. **Take the number first.** `number give R --for ID --hash H` writes the `asked` event and returns the number, so no number is ever shown that no file holds. H is the request's `hash` for an approval with one hash, else the hash of the request file (`hash requests/<id>.md`). Then post the card or message with that number. If the post fails, write `ledger append withdrawn --source file:requests/<id>.md --set request=ID --set reason="post failed"`: the number is spent, and the asker writes a new request if it still needs one. The card's id is kept by the event that records the owner's reply, which cites it.
4. **Choose the form:**
   - A **decision card** for an approval and for a question with options. The question names the R-number and the short hash; each option says what happens if it is picked. One card may cover a list of effects from one plan version, each with its own short hash.

     ```
     R-88 · 4f2c · Approve setting FLAGS_URL on production?
       Approve       the variable is set as in the plan, hash 4f2c
       Not now       nothing changes; the task stays blocked
     ```

   - A **message** for a `todo` (what to do, by when it is still useful, and "reply done R-90"), an `fyi`, and a question with a free answer ("reply R-89: your answer").
5. **Send it by urgency.** `now` goes at once. The rest waits for the next batch (actions.md, "Batching"); the number is given when it is sent.
6. **Set a reminder** for the request's `deadline` or `expires_at`, and run `status rebuild`, which lists it in `status/waiting.json`.

## Replies the owner types

Everything the owner can answer by typing carries its number, which is never reused. A reply names it:

| The owner types | Means | What the orchestrator writes |
|---|---|---|
| `approve R-88 4f2c` | approve that request at that hash | an `approval` event |
| `reject R-88` (optionally with a reason) | no | an `answer` event with `answer: "rejected: <reason>"` |
| `R-89: <text>` | the answer to a question | an `answer` event with the text |
| `revoke AR-2` (optionally with a reason) | stop that approval rule now | a `rule` event through `rule revoke` (roles/orchestrator.md, "Approving under a rule") |
| `done R-90` | the to-do is done | `effect done-by-owner` for an effect, else an `answer` event with `answer: done` |
| `accept L-412 L-415` | accept those doc edits | a `doc-edit` event per number, action `accepted`, through `lessons answer` (roles/orchestrator.md, "Doc edits") |
| `reject L-413` | no to that doc edit | a `doc-edit` event, action `rejected`; the edit comes back only with a new origin |
| `L-414: <new wording>` | accept it in the owner's words | a `doc-edit` event, action `reworded`, with the owner's text as the edit's new text |
| `show R-88` | show that request again | nothing. An open request: put its card up again, the same request at the hash it was asked with, as a message if cards fail. A closed one: post the request (`record show ID`, after `number find R-88`) and the event that closed it |
| `show P-45` | show that release | nothing. Post its entry from `status/releases.json`, or from its `numbered` event and the effect's events (`number find P-45`) once it has left that file |
| `show agent <role>` | show that agent | nothing. Post its entry from `status/agents.json` and its last checkpoint line |
| `show task <id>` | show that task | nothing. Post `tasks get <id>` from the factory's task store: its stage, flags and history |
| `show incident <key>` | show that incident | nothing. Post the factory's status file lines that name the key and the open requests that unblock it |
| `show report <date>` | show that day's daily report | nothing. Post the newest `reports/<date>*.md` as written, adding and cutting nothing |
| `/factory <name> status` | show one factory in full | nothing (commands/factory.md, "/factory status") |

`show` is how the owner, or the control page, brings an item back to chat: the page's buttons only copy these commands, and the owner pastes them. It reads records and writes none. Nothing is approved, answered or changed by `show`, nor from the page: an approval still needs the owner's own reply or card decision on the item shown, recorded as below. An id `show` doesn't know (no such number, role, task, key or report) gets that answer back, with the kinds it takes. An L-number isn't a `show` id: its doc edit is in the daily report that showed it (`show report <date>`).

One exception keeps the card: an approval of a change to principles.md or to a policy-kind doc is taken only from a card while cards work. A typed approval of one is answered by posting the card.

A reply that names no number counts in one case only (the owner's decision): exactly one approval is open (it has an R-number and no `approval`, `answer`, `withdrawn` or `expired` event; `status/waiting.json`), and the owner's meaning is clear. Then record it for that request's exact hash, as an approval or a rejection, and echo what you recorded (step 5 below). This doesn't touch the card-only exception above: an approval of a change to principles.md or to a policy-kind doc still comes only from a card. In every other case, a reply without a number approves and answers nothing: ask which item it meant. A doc edit is answered only by its L-number, and a doc edit no one answers stays unchanged: no reply means no change. A number that `number find` doesn't know, or one whose request is already closed, gets the same question back. Other roles cite this rule; they don't restate it.

## Recording a reply

For a typed reply and a card decision alike:

1. **Read it by id**: the message, or the card's decision, from the platform. The author must be the owner. A card decision carries the option picked and who picked it; a typed reply is a message the owner sent. Anything else stops here. An approval is read by its id and its author only, never by where it sits: the owner's message may also be the first message of a thread, and that doesn't make it the thread's brief, nor does a thread's brief ever count as an answer. Cite it by its id everywhere.
2. **Find the request**: `number find R-88` gives the request id and the hash it was asked with.
3. **For an approval, check the hash again.** Hash the artifact now. It must equal the hash the request was asked with and, for a typed approval that names a number, start with the four characters the owner typed (`approve R-88 4f2c`); one without them is incomplete, so ask for them. The plain reply above, with no number while exactly one approval is open, is the only one that needs none. If anything differs, the approval is void: tell the owner and put a fresh request with the current hash. Logged decisions that don't change the hashed files don't void it.
   - **A plan approved on a card** (`for: plan`, with a `plan` of `<slug>/v<N>`): run `plan check --factory F --slug S --version N --request ID` before step 4. On exit 0, record it. On exit 1 a frozen file changed and the approval is void: write nothing, tell the owner and the lead which file changed, and ask again with a fresh request carrying the current `hashes` that `plan check` printed. decisions.md isn't hashed, so a decision logged while the card waits never voids it.
4. **Write the event**, citing the reply. Every new approval given on a card cites the owner's tap, `tap:<message id>`: the tap arrives as a message of its own, and that message's id is the one to cite, not the card's (its `decision_id`). An answer given on a card cites the card, `card:<decision id>`, and a typed reply `message:<message id>`:
   - approval: `ledger append approval --factory F --source S --hash H --set request=ID --set for=FOR --set approved_by=owner` (from a card, also `--set option=<the tapped label>`; with `hashes` when one card covers several effects);
   - answer: `ledger append answer --factory F --source S --set request=ID --set answer=TEXT`;
   - a step the owner did for an effect: `effect done-by-owner INTENT --source S`. If its intent isn't written yet, write it first (`effect intent ... --approval ID`), since you write the intent for the owner's own step.
   - an approval whose source is the owner's own step (actions.md, "When the owner does the step"): the source is that step's own record, read through the adapter of the service where it happened, never taken from an agent's report. For a merge on a code host that is `pr:<number>@<merge commit>`.
5. **Echo** what you recorded in one line, so a wrong number shows at once: "Recorded R-88: approval of FLAGS_URL on production, hash 4f2c, from your card." For a card, close it with the option you recorded.
6. **Pass it on** by role (actions.md, "Answers"), and run `status rebuild`.

If the owner answers in another agent's thread, that agent cites the message id to you, and you record it the same way, after reading it by id.

## Approvals under a rule

When and how you approve under a rule, sample, suspend and revoke is in roles/orchestrator.md, "Approving under a rule"; this section says only what the owner is told.

- **A plan approved under a rule** is a notice in the next batch, with no R-number, since nothing waits on the owner: "Approved under AR-2: plan posts-week-3 v1 for content, hash 4f2c. Every condition passed."
- **A sampled approval** is its `fyi` request, sent with the next batch: "R-91 · Approved under AR-2, for your review: plan posts-week-3 v1, hash 4f2c. Nothing waits on you. Reply `reject R-91` with a reason to overturn it." A `reject R-91` is recorded like any rejection (above), and it suspends the rule.
- **A suspended rule** is told in the next batch: "AR-2 is suspended: <the bad outcome>. Plans it covered come to you on a card until you approve a change that lifts it."
- **A revoked rule** is echoed at once, as step 5 above says: "Recorded: AR-2 revoked, from your message. Plans it covered come to you on a card."
- **A rule's text**, for adding or changing a rule or lifting a suspension, goes on the change's card with the exact text, like any loosening change.

## Withdrawing

When a request is withdrawn, joins another or expires, close its card without an answer, write the `withdrawn` or `expired` event, and tell the asker. An answer that arrives later starts a fresh request with the current hash.

## If a platform step fails

The orchestrator's capability probes (30 Dec 2026) passed for decision cards, reminders, running a script bundled in an account skill, starting a thread on a named model, and messaging a thread by id. Each keeps a fallback, in case it stops working:

| Step | Fallback |
|---|---|
| Posting a decision card | The same request as a message, answered by typing `approve R-88 4f2c` |
| Reminders | Every wake compares open requests and deadlines with the clock; the steward's daily check lists what is overdue |
| Running ns.py | Write the record by hand from its template; a validator thread computes hashes and writes generated files, and each approval waits for it |
| Starting a thread on a named model | The thread switches its own model first and reports it; else the review runs in a subagent with its model set |
| A worker messaging its lead | The worker messages the orchestrator, naming its lead's role |
| A thread watching for the owner's step in an outside service | Where the service can't be watched (for a code host, a public repo), the step is an R-numbered to-do, and the lead reads its state through the adapter when its reminder fires |
