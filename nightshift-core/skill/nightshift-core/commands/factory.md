# /factory

The one command for setting up nightshift in a project and changing it. The owner types it in the project chat; only the orchestrator runs it. When a lead or any other thread is asked to run `/factory`, it writes a request to the orchestrator with the command text and stops there: only the orchestrator proposes and applies changes.

The owner never edits nightshift's settings files by hand. Every command below turns into a **change** (`changes/<id>.md`) that goes through one path, so every setting in force has a validator run, a class, an approval where needed and a ledger copy.

Arguments, outputs and exit codes of every `ns.py` command named here are in `docs/cli.md`; record fields are in `docs/formats.md`; config fields and the merge rules are in `docs/config.md`. This file says when to run what, and doesn't repeat them. `ns.py` below means `python3 <skill>/scripts/ns.py --role orchestrator`, with `--root` the project's `nightshift/` folder.

## Commands

| Command | What it does | Change class |
|---|---|---|
| `/factory init` | Sets up nightshift in this project | loosen (card) |
| `/factory new <type>` | A short interview, then a new factory of that type | loosen (card) |
| `/factory <name> <change in words>` | Any change to a factory's settings, such as "raise worker limit to 4" | by the fixed list |
| `/factory <name> pause` | Switches off its schedules, stops its threads after their current step, starts nothing new | tighten (at once) |
| `/factory <name> resume` | Turns back on exactly what the pause turned off | loosen (card) |
| `/factory all pause` | Pauses every factory; the steward keeps running | tighten (at once) |
| `/factory <name> update type` | Copies in a newer version of its type and shows what changes | by the fixed list |
| `/factory status`, `/factory <name> status` | Every factory in a few lines, or one in full | none: read only |
| `show <id>` | Puts a card or record up again | none: read only |
| `/factory <name> end` | Ends a factory: hands over or closes what it holds, switches it off and archives its folder | loosen (card); tighten when `factory end-check` says its `ends_when` is met |
| `/factory remove` | Ends every factory and the steward; `nightshift/` and the ledger stay | loosen (card) |

A project-level change (init, `all pause`, `remove`, nightshift.yaml, principles.md, `rules/`) is proposed with `--project`; a factory's with `--factory <name>`, and it may carry only that factory's files and nightshift.yaml.

## The change path

Every command that changes something takes these steps, in this order. Each is safe to repeat.

1. **Propose.** Write the proposal as a markdown file: front matter with `command` (the text as typed) and `short` (about 28 characters), and in the body one fenced block per file, holding the whole new file, with its path under `nightshift/`:

   ````
   ---
   command: /factory website raise asks to 5
   short: Website asks 3 to 5
   ---
   ```yaml path=factories/website/factory.yaml
   factory: website
   asks_per_day: 5
   ```
   ````

   Then `ns.py change propose --factory website --from FILE`. It writes the change file with the diff of the effective rules, the class (`tighten` or `loosen`, by the fixed list in classify.py) and the change's hash. Write each file whole, from the file in force (`factories/<name>/factory.yaml`): change only the fields the owner asked about. A factory.yaml holds only overrides of its type; to go back to the type's value, drop the field.
2. **Validate.** Start a short validator thread with `roles/validator.md`, giving it the change id and hash. It writes the validator output into the change file. If it reports findings, tell the owner what they mean in a sentence or two, fix the proposal and propose again; the old change is left as it is. Nothing is applied without a passing validator output for this exact version. For a pause or `all pause`, run the validator command yourself in this session (the fallback validator.md allows), so stopping a factory never waits on starting a thread.
3. **Class.** A tightening (lower limits, fewer auto actions or tools, an extra check, a pause) applies at once: go to step 5, then tell the owner what changed in one line. Anything else is a loosening, including what looks harmless.
4. **Approve.** For a loosening, request approval as actions.md says, with `for: change` and the change's `hash`: one card showing `short`, the diff and the first 4 characters of the hash. When the owner approves, confirm the author (replies.md) and write the `approval` event. A typed accept of a doc edit only puts it on a card: an accepted edit to principles.md or a policy doc becomes a change here, proposed with the accepted text and citing the `doc-edit` accept event, and it applies only once the owner approves the card (`lessons apply` refuses these docs).
5. **Apply.** `ns.py change apply <id>`. It refuses without the validator output, without the approval for a loosening, if the change file was edited after it was proposed, or if a file it replaces changed since the proposal (then propose again from the file in force). It runs its steps and records each one. When a step is yours (`waiting_on` in the result), do it, then confirm it:
   - `agents`: start each standing thread it lists (the factory's leads; at init, the steward) and record it with `ns.py agents set`. At init, also record yourself as `orchestrator`, with `--thread coordinator`, since you are reached by the coordinator route rather than a thread of your own (actions.md, "Answers"). A new lead's start brief asks it to add the factory's label to its task store through the task store adapter, where the adapter has labels. The check is automatic: run `change apply <id>` again.
   - `todos`: raise each setup to-do from `ns.py setup todos [--factory NAME]` that has no request yet and whose check, if it has one, doesn't pass, as a `todo` request with its `topic`, batched as actions.md says. A to-do whose check passes is withdrawn, never answered (roles/orchestrator.md, "Setup to-dos with a check"). Automatic check.
   - `schedules-off`, `schedules-on`: create, update or remove the platform's scheduled tasks to match `status/schedules.json`, switched off first and on at the end (so a half-applied change never fires a schedule). Every schedule is a fresh run that wakes its role's current thread (`templates/schedule-run.md`). Then `change apply <id> --did schedules-off` (or `schedules-on`).
     - A platform that can't create a task switched off: create it, then switch it off at once, before anything else. A platform may also start a task a few minutes after its time; that drift is expected, and nothing in nightshift depends on the exact minute.
     - If you can't create or switch scheduled tasks yourself, the role's own thread does it: message it, by role, with the entries from `status/schedules.json` it must match and whether they go off or on. It reports each task's id and state; check them against `status/schedules.json`, then confirm the step with `--did`. The change's approval is untouched, only who presses the button changes; tell the owner in one line which thread did it.
   - `notify`: message the factory's live threads (from `status/agents.json`) with the new policy hash: running agents finish their current task under the new rules and start nothing new above a lower limit. Then `--did notify`.
   - `stop-runs`, `restart-runs` (pause and resume): message each listed thread; then `--did` the step.
6. **Finish on the next wake.** Run `ns.py change resume` on every wake, before `config check-hash`. It finishes every half-applied change from its last recorded step, and lists the steps that wait on you and which factories are paused. If a step fails again on resume, stop: leave the change as it is, and put one question to the owner with the step and its error. There is no rollback command in this version: going back is a new change, proposed from the ledger's previous approved copy of the files.

The ledger keeps the approved copy of every file (`change` event), which `config check-hash` compares on every wake. POLICY.md is rendered from the effective rules at each apply (`ns.py policy render`); it lists the factory's actions, each exception above its type and the principles in force.

## /factory init

Run once per project. `init` refuses if `nightshift/` already exists, and, after a remove, while another init change waits.

1. Write nightshift.yaml with the owner, one question at a time where a value isn't clear: the time zone, the models, `threads_max`, the steward's time, the daily report's time (after the steward's) and the weekly review's day and time, the project's repos and which adapter each service role uses (`null` until chosen). `factories` starts empty. Only set `commit_author` when a code host is used, with the code host's noreply address.
2. Take the project's `principles.md` (at the top of project files). Where it differs from the rules in this skill, write the edits into the new copy and list each on the card. These are its home (`nightshift/principles.md`), who changes it ("changed only with the owner's approval, written by the orchestrator"), and the exception for plans inside an automatic factory's envelope where a principle says nothing starts without an approved graph.
3. `ns.py init --from FILE`, where FILE's body holds `nightshift.yaml` and `principles.md` as fenced blocks. It creates `nightshift/` with its folders, empty status files and nightshift.yaml, and proposes the init change, which carries both files and moves principles.md in. Nothing runs yet.
4. Take the init change through the change path. Its card shows the principles edits. Applying it starts the steward's standing thread and creates its three schedules (the daily run, the daily report and the weekly review, at the `steward`, `daily_report` and `weekly_review` times), leaves a pointer where principles.md was, and raises the project's setup to-dos.

A project initialised before the daily report existed gets its two schedules through a project change (`change propose --project`) that sets `daily_report` and `weekly_review` in nightshift.yaml. The owner approves it on its card, and applying it creates the schedules in the same schedule steps as any change. A report schedule is listed only once an applied change switched it on (init, or a change that sets a time nightshift.yaml didn't have, which `change propose` records in the change's `schedules_on`, inside the hash the owner approves). A time already in nightshift.yaml, or a new skill version, never adds one by itself: a change switches on only a time it sets differently from the file, so to keep the same time, one change takes it out and the next sets it again.

## /factory new <type>

1. Find the type in the skill's `types/<type>/` (the master repo's copy). Say its name, version and one-line description.
2. Interview the owner **one question at a time**, each with the type's value as the default: the factory's name, its goals (one to three), areas and their paths, limits, which actions are auto, tools, scope, triggers, and the first context docs. Ask only what differs from the type; a factory.yaml holds only overrides. Any answer above the type's limit is allowed, but it is a loosening and shows on POLICY.md as an exception. When the project already has a factory that shares roles or inputs with this one, such as a second factory of the same type, two more things differ:
   - **Its lead's name.** Two factories never share a lead role, because `status/agents.json` keeps one entry per role. In `agents`, set the type's lead to `null` and add the new name with the type's fields for its lead (the same `role_file`), then name it as each area's `lead`.
   - **`primary`, per kind.** For each intake kind that both take from the same source, exactly one factory is `primary`. Ask the owner which. Write the whole `intake` list in this factory.yaml, with `primary: true` on each kind it is primary for and `primary: false` on each kind the other one is. If the other factory's own setting has to change, make that change first, with `/factory <other> ...`.
3. Propose with `type_from: <path to types/<type>/>` in the front matter (the lock takes the repo and commit from the skill's `SOURCE.yaml`; give `type_source: {repo, commit}` only for a type folder from somewhere else that isn't a git checkout) and factory.yaml in the body. `change propose` copies the whole type into `factories/<name>/type/`, writes `type.lock.yaml`, and adds the name to nightshift.yaml's `factories`. `ns.py type copy <name> --type DIR` shows the same copy without proposing anything.
4. Take it through the change path. Applying it starts the factory's lead and raises the factory's setup to-dos: only for the services and triggers it actually uses. Until they are all done, the factory shows "setup incomplete".

## /factory <name> update type

Propose with `type_from` as in `new`, and factory.yaml unchanged. The diff shows what the new type version changes in the effective rules; anything that loosens waits for the owner. The principles the project leaves out are carried over from the old lock.

## Pause and resume

- **Pause** writes a pause record into the change: the factory's schedules that are on and its live threads. Apply tells each thread to finish its current step and stop, and switches off each listed schedule. Nothing changes outside: an alert for a paused factory is still filed in its intake, without waking the lead. While paused, start no agent for it.
- **`/factory all pause`** is one project change covering every factory not already paused. The steward keeps running.
- **Resume** (one factory at a time, also after `all pause`) turns back on exactly the schedules the pause listed, and tells its threads they may go on. It is a loosening (not on the fixed tightening list, because it starts work again), so it waits for a card.

## End and remove

- **End** carries no files from you: `change propose --factory <name>` builds the end block (docs/formats.md, "Ending a factory") from the factory's open tasks, requests, effects waiting for a check, schedules, tool grants, outside to-dos, docs, announcements and agents, and where each goes; the card shows it. For a temporary factory, the proposal runs `factory end-check` itself and records its result as `condition_met`; when it says met, the end is a tightening and applies at once, else it waits for a card (a `condition_met` in FILE is refused). To hand a doc to a role instead of archiving it, give `docs_to: {<path>: <role>}`. The change file lives in the project's `changes/`, since the factory's folder moves to `archive/` while steps remain. The validator refuses an end while another factory's open task waits on this factory's `provides` and no hand-over is listed.
- **Apply** runs the end's steps in order, each safe to repeat: hand open tasks to the receiving factory's intake and close the rest through the task store's `close` operation, withdraw open requests and every doc edit not applied yet, hand effects waiting for a check to you (`effects`), end its announcements, switch its schedules off (`schedules-off`), remove its tool grants (`tools`), raise the outside to-dos, archive docs, or hand them over (a doc in the factory's folder moves to the project's `context/<name>/`; `docs-hand-over`: tell the named role that path), end its agents, write `final-report.md`, move `factories/<name>/` to `archive/<name>-<date>/`, then write nightshift.yaml without it and rebuild status. Do each step it waits on, then `--did` it.
- **`/factory remove`** is proposed with `--project` and carries no files: one card with an end block per factory, every schedule (the steward's too), and the setup to-dos to undo outside. Applying it ends every factory as above, switches every schedule off, ends the steward and raises the undo to-dos, one per setup step even when two factories share it. `nightshift/` stays, with the ledger, as the record; every schedule stays off until a later `/factory init` starts over (init is allowed again then).

## /factory status

Read only. For each factory in nightshift.yaml, one line from its `status.json` and the files below; with a name, all of it:

- state and reason, from `factories/<name>/status.json`; "paused" if `change resume` lists it as paused;
- open approvals and to-dos, from `status/waiting.json`;
- "setup incomplete: N to-dos" while `ns.py setup todos --factory NAME` shows any not done (and the project's own, from `setup todos`);
- its agents and their models, from `status/agents.json`;
- with a name: its policy hash and exceptions (POLICY.md), its open changes, and its schedules.

## show <id>

`show R-88` looks the number up (`ns.py number find R-88`) and puts the request's card up again with the same hash; `show agent <role>`, `show task <id>`, and a record id (`ns.py record show <id>`) put the record up as a short summary. Nothing shown this way is approved by being shown.
