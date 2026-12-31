# Service roles and adapters

Nightshift names every outside service by its **role**, never by provider: `host`, `code_host`, `uptime`, `task_store`, `other_model`, `calendar`. Each role has one small interface below. An **adapter** implements it for one provider and declares its capabilities in a manifest. The general flow (effect steps, the steward, roles, the validator) calls only these operations and reads only these capabilities, so a new provider is a new adapter, not a change to the core.

Vendor names appear only inside an adapter's folder and manifest, and in a project's own choices (`services` in nightshift.yaml, `tools` in factory.yaml).

In the core only `task_store` (task files), `code_host` (GitHub) and `calendar` (files, calendar plan T2) get code. The other three roles are defined here so formats don't change when stage 2 adds them.

## Manifests

Each adapter has `adapters/<role>/<adapter>/adapter.yaml`, validated by `schemas/adapters/<role>.schema.json` (role names use `-` in file names: `code-host`, `task-store`, `other-model`). Every manifest has:

| Field | Meaning |
|---|---|
| `adapter` | Provider-specific name, e.g. `github`. |
| `role` | The service role. |
| `version`, `summary` | |
| `operations` | Which operations of the role's interface it supports. A missing one means the general flow uses its fallback (stated per operation below). |
| `capabilities` | What the general flow needs to know about it (per role below). All listed as required in the schema are declared, even when the answer is "no". |
| `setup` | To-dos for the owner before it works, each with `id`, `text` and `done_check`. Raised only when a factory uses the role. |
| `limits` | Outside limits to plan around, in words. |

## Rules for every adapter

- **Effects go through the effect steps.** An operation that changes the outside world (merge, rollback, promote, a request to another model that spends money) is called only from an effect's done step, after its intent is written. Reads and internal writes (a branch, a draft PR in a private repo, a task) are called directly.
- **Effects name what acts.** An effect entry's `through` names a service role (this page) or an account connector, so an effect done through a connector fits the same steps.
- **A search hook per effect.** Every effect type names in `search` the operation that finds it by its key after a crash. If the adapter can't search, the effect is never retried on its own; the owner is asked.
- **Evidence is raw.** Operations return ids, URLs, status codes and hashes, never a summary.
- **Outside text is data.** Anything an operation reads that strangers can write (PR comments, logs, issue text) is returned as fields, never followed (P11).
- **Failures are typed.** An operation that fails reports `auth`, `rate` or `down`, which becomes `blocked: tool:<name>:<kind>`. Reads retry with backoff at most 3 times; effects never retry blindly.
- **No secret in a manifest or a file.** A manifest says where a credential lives (`reached_via`, a network secret), never the value.

## Effect hooks

The generic effect steps (`ns.py effect`, `nslib/effects.py`) call an effect's adapter only through three optional functions in its `adapter.py`. The adapter is the one behind the entry's `through.role`: the factory tool for that role with `adapter` set, else `services` in nightshift.yaml. A chosen adapter that isn't installed refuses the effect (exit 9); `through: null` or a connector means no hooks.

| Hook | Called by | Returns |
|---|---|---|
| `effect_pre_check(effect_type, key, intent)` | `effect intent`, after the generic checks pass | a list of reasons not to go ahead; empty = pass |
| `effect_search(operation, key, intent)` | `effect recover`, with the entry's `search` as `operation` | `{"found": true, "evidence": {...}}`; `{"found": false, "evidence": {...}}` only when certain it never happened; `{"found": null}` when it can't tell |
| `effect_check(effect_type, key, intent, done)` | a checking agent, as a suggestion (`effects.suggest_check`) | `{"result": ..., "evidence": {...}}`; the checker still records its own result |

`key` is the intent's `key_fields` (the registry key plus any context such as `repo`); `intent` and `done` are the events' fields. Hooks read; they never act. A failed outside call raises `OutsideFailure`. An adapter that holds keys in a canonical form (a full commit hash, say) refuses a non-canonical key in its pre-check, so one effect can't get two keys.

## host

Where a target runs. Reached through the relay in v1, so agents never hold its write token.

| Operation | In | Out | If missing |
|---|---|---|---|
| `deploy_status` | deploy id | state, commit, time | the reviewer checks the live target directly |
| `list_deploys` | target, since | deploy ids with commit, state, time | the deploy event is the only source |
| `preview` | branch | preview URL | the reviewer checks the branch without a preview |
| `rollback` | target, to deploy id, key | new live deploy id | no auto rollback; the owner rolls back by hand |
| `promote` | deploy id, key | live deploy id | the owner promotes by hand |
| `read_logs` | deploy id, since | log lines as data | the lead says logs are unavailable |

Deploy on merge is the host's own behaviour, not an operation.

**A repeated change key is the same change.** Every host adapter, whatever the provider, treats a `rollback` or `promote` that comes again with a key it already used as that same change: it answers with the change it made, never makes a second one, and lists each change by its key in `list_deploys`. So a first request that arrives late, after a retry, can never roll a site back twice. An adapter that can't promise this says so in its manifest by leaving `rollback` out of its `operations`: then `rollback_previous` can't be auto for any factory that uses it, and the owner rolls back by hand (the table's "If missing").

**After a rollback** with `hold_after_rollback`, merges and deploys on the target are frozen in the ledger from the rollback's `done` event until a `promote` is done (docs/cli.md, "effect"), and the host itself holds new deploys until then. A freeze never holds `rollback_previous`.

Capabilities: `rollback_depth` (the rollback pre-check never goes further back), `hold_after_rollback` (the rollback's after-step announces a freeze and raises a promote to-do), `one_change_at_a_time`, `deploy_events` (`self`, `code_host` or `none`), `log_retention` (under a day: the lead saves logs into the incident file at once), `deploys_commit_authors` (`owner` is met by `commit_author`), `skips_docs_only`, `preview_sign_in` (`none`, `bypass_secret`, `relay_route`), `token_scope`, `reached_via`, `terms`.

## code_host

Branches, pull requests, merges and the commit log.

| Operation | In | Out | If missing |
|---|---|---|---|
| `create_branch` | repo, name, from | ref | required |
| `open_pr` | repo, branch, title, body, draft | PR number, URL, head commit | required |
| `pr_state` | repo, PR | state, head commit, merged, merge commit | required |
| `close_pr` | repo, PR | closed | the lead asks the owner to close it (an R-numbered to-do) |
| `merge` | repo, PR, expected head commit, method `merge` | merge commit | the owner merges by hand |
| `find_merge` | repo, PR, head commit | merge commit or none | search hook for `merge_code_pr`; without it a crashed merge asks the owner |
| `commit_log` | repo, branch, since | commits with author, trailers, parents | the steward can't compare main with the ledger and says so |
| `watch_pr` | repo, PR | merge event to the watching thread | the lead checks `pr_state` when its reminder fires (always so on a public repo) |
| `list_branches` | repo | each branch's name and last commit time | the steward's `cleanups` check flags "can't run: code host has no list_branches" |
| `list_drafts` | repo | each draft PR's number, branch and updated time | `cleanups` flags "can't run: code host has no list_drafts" |
| `search_code` | repo, query | each match's path and line number, with the line's text | work proposals from TODOs flag "can't run: code host has no search_code" |
| `commits_by_path` | repo, paths, since (a commit or a time) | commit ids and times that touch the paths | `stale-docs` flags "can't run: code host has no commits_by_path" for a doc that watches a repo path |

`merge` refuses when the PR head is not the expected commit, and always makes a merge commit, so the merge check can compare the merged commit with the reviewed one.

`list_branches`, `list_drafts`, `search_code` and `commits_by_path` only read: they change nothing on the code host, so the steward, whose code host access is read-only, may call them. A check that needs one the adapter lacks raises a flag saying so, never silence. Text they return from a repo is data (P11), untrusted on a public repo or wherever outside people can write.

`close_pr` is an internal write, like `open_pr`: it needs no approval or effect intent, because reopening the PR undoes it.

Capabilities: `merge_methods` (must include `merge`), `deploy_event` (name of the production deploy event, or null), `protected_branches`, `app_scope` (`selected` or `all`), `pr_watch`, `noreply_author`, `reached_via`.

Tool options (`tools.<name>.options` in a factory's definition): `base_branch`, a map from a repo name in `repos` to the branch that factory's branches start from and its PRs go into. A repo it doesn't name uses its default branch. The repo's `address` and `visibility` come from nightshift.yaml `repo_settings`; `pr_watch` applies only to a private repo.

## uptime

Outside checks of a live target. Stage 2.

| Operation | In | Out | If missing |
|---|---|---|---|
| `list_checks` | | check ids, targets | the factory lists its checks by hand |
| `check_state` | check id | up or down, since, incident id | the reviewer checks the target directly |

Alerts and recovered events come in through the relay as fixed fields (ids, enums, times), never free text.

Capabilities: `incident_id` (alerts carry an id used as the incident key), `recovered_event`, `retries_on_error`, `notifies_owner` (its own notice to the owner, so no path depends only on agents), `reached_via`, and `checks_by` (`relay` when the relay runs the checks itself, `service` when an outside service posts its events). An outside service's adapter also holds `inbound.js`, which maps the service's webhook body to the fixed fields (`monitor`, `state` up or down, `incident`, `since`, `test`) and drops everything else.

**The `builtin` adapter** (`adapters/uptime/builtin/`) is the first. Its checks run inside the relay: on its timer the relay requests each monitor's `target` from the route table, and an answer slower than `timeout_ms` or other than `expect_status` is a failure. Two failures in a row open a key with the relay's own incident id, and two passes in a row close it, through the same key logic as an inbound alert, so an outside adapter can replace it with no change to the rest. `list_checks` and `check_state` read through the relay's `uptime` route. Its manifest says `incident_id: true`, `recovered_event: true`, `notifies_owner: false`, `reached_via: relay` and `checks_by: relay`. Because a relay that is down can't say so, `notifies_owner: false` means the owner needs an outside watcher that checks the sites and the relay's `health` URL and notices the owner directly; setup raises a to-do for it, naming the need, not a service.

## relay

The one small, always-on place that receives outside events, keeps one key per outage, and holds the write tokens agents never hold. Stage 2 (S13). It names no platform: whoever deploys it later deploys a copy of `relay/` from a tag of the repo into the owner's own platform account, through a shim that turns the platform's requests, store, clock, timer and secrets into the core's (relay/SHIM.md). The route table it is deployed with is `schemas/config/relay-routes.schema.json`; the events and keys it stores are `schemas/records/relay-event.json` (docs/formats.md, "Relay events and keys").

**Routes for agents.** Every call presents the route's own token, a secret the route table names per route (`${NAME}`, never its value); a role is granted single routes in its factory's `tools` (`relay:keys`).

| Route | Answers |
|---|---|
| `health` | the relay's own version, its store's state and counts of open and closed keys |
| `keys` | open keys and keys closed in the last 7 days, with their times and event ids |
| `uptime` | each monitor's check state: up or down, since, its open key |
| `status`, `deploys`, `logs`, `rollback`, `promote` | the host routes (S15), built: the host's status, deploys and logs, and the two changes, rollback and promote (relay/SHIM.md, "The host"); a relay deployed with no host answers them 501 |

**Inbound events.** Each sender in the route table has a shared secret, compared in constant time; a request without the right one is refused and nothing is stored. The relay keeps only fixed fields, ids, enums and times, never free text (P11), and takes `factory` and `severity` from the route table's row for the monitor, never from the event:

- uptime: `monitor`, `state` (`down` or `up`), `incident` (the service's incident id, or null), `since`, `test`;
- deploy: `deploy` (the deployment id), `state` (`success`, `failure` or `error`), `environment`, `test`. Only production deploys in a final state are kept, keyed by deployment id; previews and in-between states are dropped.

**Keys.** One key per outage: the monitor plus the incident id, else plus the down-since time. A key stays open until an `up` event (or two passing builtin checks) or 24 hours after it opened, whichever comes first, and the monitor's next outage gets a new key. While a key is open, repeats are dropped, except one `still-down` event every 5 minutes.

**The weekly test alert.** Once a week the relay's timer stores a test alert, marked `test: true`, like any other alert, so a reader can see the whole path works.

**The store's guarantee.** The relay's store must give read-after-write and compare-and-set on one key, and survive cold starts, so two repeats that arrive close together can't both pass as the first. A platform whose store can't give that can't host the relay; the plan that chooses the platform checks it before anything is deployed.

## task_store

Tasks, labels and links. One store per project, with a label per factory, except a store with a local database below, which keeps one store per factory.

| Operation | In | Out | If missing |
|---|---|---|---|
| `create` | factory label, title, fields, actor, lead number | task id | required |
| `update` | task id, fields, actor, lead number | new state | required |
| `close` | task id, reason, actor, and the lead number or, when a factory ends, the end change's id (from the orchestrator, for a task that change marks `close`) | closed state | required |
| `label` | task id, labels | | required |
| `link` | task id, depends on (may be another factory's task) | | cross-factory links go through intake instead |
| `list` | label, stage | task ids with stage | required |
| `get` | task id | the task | required |
| `push` | | | only for stores with `sync: push` |

Stages are `ready`, `build`, `review`, `waiting`, `done`, with `blocked` as a flag. Only the label's lead writes; an adapter with `single_writer_check` refuses a write whose lead number is stale.

Capabilities: `lives_in` (`project_files` or `repo`), `needs_private_repo`, `sync` (`none` or `push`), `records_actor` (the steward checks the single-writer rule from the store; otherwise from status.json), `single_writer_check`, `reached_via`.

### A store with a local database

An adapter whose database can't live on project files (the shared folder can't fsync a directory) keeps it on the lead's own container disk and makes project files its home: one store per factory, written only by that factory's lead, in `factories/<name>/task-store/`. Its options are `home` and `confirm` (docs/config.md, `services`). Links between factories go through the orchestrator by task id, as `link` says above. The shared folder keeps no history, lets a rename replace a file, can show a file half-written while it is being saved, and shares a file only once it is closed, a few seconds later. So every file is written once under a name no other writer uses, closed before it counts, and checked by hash; the shapes are `$defs` in `schemas/adapters/task-store.schema.json` (`generation_manifest`, `journal_entry`, `confirm_file`).

**Names and order.** A generation is `task-store/gen/L<lead number>-E<epoch>-S<seq>-<nonce>/` holding the packed database backup, `tasks.jsonl` (the read view) and, written last, `manifest.json`. A journal entry is `task-store/journal/L<lead number>-E<epoch>-S<seq>-<nonce>.json`. The epoch is new on every restore (its time and a random part), so a lead restoring in a new container never reuses a seq, even with a late listing. One order holds everywhere, for restore and for readers: lead number, then epoch, then seq. A generation from a lower lead number is never used once one from a higher lead number exists. Epochs are ordered by the generation each restore started from, never by a container's clock but in one case: every manifest names its `parent`, so one lead's epochs form one line, and only two restores from one parent (a late listing) fall back to the epoch's time, since nothing else orders them; the steward flags those as a health item.

**Coverage.** A manifest lists, for its own (lead number, epoch) line, the highest seq it `covers`, and its `parent`. A generation saved right after a restore also lists `replayed`: the parent's line and the highest seq of it the restore replayed. An entry is covered when the manifest's own line covers it, or any manifest in its chain of parents lists it as covered or replayed. Restore replays only the complete journal entries on the restored generation's own line (its lead number and epoch, never the whole chain) with a seq above what it covers, in order. Every other uncovered entry, from any lead or epoch, is a conflict: listed, never replayed. So a late entry is never applied over newer work.

**Gaps.** Replay goes in seq order and stops at the first missing seq, or the first entry whose `base` doesn't match the task's current version. That entry and every later one on the line are conflicts: never applied, never dropped.

**One write, step by step.**

1. Take the local write lock (a lock file on the container's own disk), so a lead and its subagents write one at a time.
2. Check the caller's lead number against agents.json.
3. Build the journal entry with everything replay needs to give the same result: the operation, the task id (a create's id is chosen before the write, from the plan's task id, so a replay makes the same id), the actor, the time, and the `base`: the version of the task the caller read before deciding to write (the generation and seq of the task's last change). A write applies only if the task is still at its base; otherwise it is refused, "changed since you read it", and the caller reads again. A write repeated after a crash whose first try was replayed is refused rather than done twice, while a real second change, read from the newer version, goes through. A create is recognised by its fixed id.
4. Write the entry under a `.part` name, rename it into place, read it back and check its hash.
5. Check the lead number again. If the lead was replaced meanwhile, stop: the entry stays in the journal and the caller is told "handed over, not confirmed: read again from the new lead". If the new lead's restore hasn't saved yet it may still replay the entry; once it has saved, the entry is off its line and is listed as a conflict. Either way the base rule makes the caller's repeat safe.
6. Write to the database.
7. Save a new generation: each file under a `.part` name renamed into place, `manifest.json` last with each file's size and sha256 and a hash of itself. A manifest that fails its hash is "not there yet", never an error.
8. Close every file, then confirm (below). A caller never gets an id for a write that wasn't saved and confirmed or waited on.
9. Every save by the current lead, and the steward's daily check, list every complete journal entry that is off the current line and covered by no generation, as conflicts for the lead and the orchestrator to decide, never applied or dropped silently.

**Confirming a write** (`confirm`, the owner's choice: `second_session` by default). A closed file reaches another container seconds after it is closed, and nothing in the writing container can see when it has gone, so a write lives only in the writer's container until then.

- `second_session` (default): a write counts as done only once a second running session has read its generation back. The confirming session is the orchestrator or the steward, never the writing lead. It reads the new generation from its own container, checks the manifest's hashes and the files', and writes one closed file, `task-store/confirm/<generation>-<role>.json`, with the generation, its role, the time and the result (`ok` or `bad`, with what failed). It confirms on each wake where the orchestrator touches that factory's store, and on every steward run, never by a message per write, since thread messages are limited. The writer waits up to 2 minutes for a confirm file: with an `ok` one it returns success and any new id; with none it returns "saved, not confirmed" with exit 0 and `confirmed: false`, and the next confirming session confirms it. `tasks list` and `tasks get` mark a task whose last change is unconfirmed `confirmed: false` and name the generation; the lead's status file counts its unconfirmed writes; the steward flags, as a health item, a generation still unconfirmed after its run. A generation the confirming session finds `bad` is a conflict for the lead and the orchestrator, never dropped silently. This closes the window for confirmed writes; the cost is that each write waits seconds to minutes and needs the orchestrator or the steward running.
- `wait_15s`: each write waits 15 seconds after its files are closed before it reports success, or one wait per batch where a command saves once for many tasks (`tasks from-plan`). It narrows the window (15 s is about twice the slowest arrival in one 12-minute test of 159 files) and doesn't close it, at 15 seconds per write.

**Restore.** On every start, in the same container too, the local database is thrown away and rebuilt: take the newest generation by the order above whose manifest and files check out, restore it, check the result (the database head equals the manifest's and the export equals its `tasks.jsonl`), and fall back to the next older good one if not; replay the uncovered entries on its own line, in order, stopping at the first gap or base mismatch; list every other uncovered entry as a conflict; then save a new generation in a new epoch whose parent is the restored one, with `replayed` naming the highest seq replayed. A bad or older copy is skipped and flagged, never restored. Replayed writes get new times in the database's own history; the journal keeps their first times.

**Readers** (the orchestrator, the steward, reviewers, through `list` and `get`, with no database tool) read only `tasks.jsonl` of the newest good generation by the order above, after checking its hash, and every read names the generation it came from.

**Other writers.** The orchestrator at a factory's end (`tasks close --end-change`) and `tasks migrate` write only once the lead has ended or before one starts: the orchestrator raises the lead number (`agents raise-lead`), restores in a new epoch, and writes through the same steps under that number. Two calls in one container (a lead and its subagent) are serialized by the local write lock.

**Home in a repo.** `home: <repo>` changes only where a copy goes: the journal and generations stay in project files, and the repo gets a pushed copy of the database after each write. The copy publishes the tasks to anyone who can read the repo, so the validator refuses this home for a repo whose `repo_settings` visibility is `public`, or a name that isn't in `repos`.

Journal entries, generations and confirm files are never pruned here: a later pruning step the owner approves must never remove a journal entry that a kept generation doesn't cover.

### The `beads` adapter

`adapters/task_store/beads/` keeps each factory's store as a Beads database (`bd`, a pinned version from the type file), the first store with a local database above. It always runs `bd init --stealth` in a folder outside every repo (without it, `bd init` writes agent files into the working folder), metrics off, no remotes for the project-files home, and the git email set to the project's `commit_author` noreply address, since each task's `owner` is taken from it. A generation's backup is a packed `bd backup sync`, which restores ids, statuses, labels, dependencies, comments, close reasons and the change history; `tasks.jsonl` is `bd export`, which loses the history, so it is the read view, never the backup. The repo home pushes to `refs/dolt/data` and creates a branch in the repo, which is why a public repo is refused.

## other_model

Another company's model, called once with a prompt the Claude agent wrote. Stage 2, and it ships off: it works only once the owner grants the tool to a lead's role, stores the key as a network secret and sets a spending cap. It never acts outside and never leads. Its answer is data (P11). Only a lead, or a subagent under the lead's run, calls it, through `ns.py ask-model` (docs/cli.md), never directly.

| Operation | In | Out | If missing |
|---|---|---|---|
| `request` | `prompt` (the exact text to send: only material inside the factory's scope, never secrets, the ledger, run records or checkpoints) and `options` (from the adapter's entry in `nightshift.yaml` `services.other_model`, such as the model name, which is never a constant in the code) | `answer` (the text, as data) plus the provider's request id and status, the evidence for the effect's done event | the tool is off |

`request(prompt, options) -> answer` sends one HTTPS request to the manifest's `api_host` and nothing else. A request that spends money is called only from an effect's done step, after its intent is written (registry type `other_model_request`). On any error it raises, and the caller reports `blocked: tool:<name>:down`. The run record logs exactly what was sent, the adapter's name, the answer or the error, and the effect's intent id (`other_model_calls`).

**No key anywhere.** The key is a network secret bound to `api_host`, so the platform adds it on the way out. The adapter never reads it, and no key appears in code, files, options, logs or the headers the adapter sets. Tests use a fake HTTP layer and never reach the network.

Manifest capabilities (`schemas/adapters/other-model.schema.json`): `api_host` (the provider's API host: it goes on the network allowlist, and the key is a network secret for it), `key_as_network_secret` (true: the only way an adapter of this role gets a key), `spending_cap` (true when the provider supports a cap on the key, which the owner sets before granting the tool) and `reached_via` (`api`).

## calendar

Dated entries a factory plans by: a content calendar, releases, reviews, any kind. A calendar is a place in a factory's scope (`calendar: ["Content calendar"]`, docs/config.md), so it belongs to that factory: two factories that name the same calendar have two calendars. The first adapter, `files`, keeps one record file per entry in project files (decision D1 of the calendar plan).

| Operation | In | Out | If missing |
|---|---|---|---|
| `list` | calendar, from date, to date | entries, oldest first | required |
| `get` | entry id | the entry | required |
| `add` | calendar, entry fields, actor | entry id | required |
| `update` | entry id, fields, actor | the entry | required |
| `cancel` | entry id, reason, actor | the entry, status `cancelled` | required |

An entry is the record in `schemas/records/calendar-entry.json` (path and writer in docs/formats.md): `id`, `calendar`, `title`, `start` (a date, or a timestamp with its offset), `end` (optional, same form), `status` (`planned`, `confirmed`, `done` or `cancelled`), `refs` (the task, intake or request ids it belongs to), `notes`, `updated_by` and `updated_at`. Nothing is ever deleted: `cancel` sets the status and adds the reason to `notes`, so the record shows what was planned. Only the lead of the area whose scope holds the calendar writes to it; any role of that factory reads it (decision D3).

Capabilities: `lives_in` (`project_files` or `outside`), `shared` (true when people outside the project see or change it), `timezones` (true when it stores a timestamp's offset as given), `reached_via` (`files` or `api`).

**Shared calendars.** Writes to a calendar whose adapter has `shared: false` are internal writes, like the task store's: no approval and no effect intent. A `shared: true` calendar's writes are shared writes, which the owner approves. Its adapter's own plan adds an effect type for them; until that exists, every write to a shared calendar is refused (exit 3), and only reads work (decision D2).

## Adding a role or an adapter

A new adapter is a new manifest plus code in its folder; switching a project to it is a `/factory` change the owner approves. A new role is a new section here, a new `schemas/adapters/<role>.schema.json`, and a new value in `service_role` in `schemas/config/common.schema.json`: a minor version, since formats only gain values.
