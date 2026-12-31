# Config: nightshift.yaml, factory types and factories

This is the contract for nightshift's settings files. The schemas in `schemas/config/` are the source of truth; this page says what they mean and how they combine. Record formats (requests, ledger events, status files) are in `docs/formats.md`. Service adapters are in `docs/adapters.md`. The effect registry is in `registry/`.

"The owner" below is the one person a project runs for. Agents never edit these files by hand: only the orchestrator writes them, through `/factory`, after the owner approves the exact version (or at once, for a tightening).

## The four files

| File | Where | Written by | Schema |
|---|---|---|---|
| nightshift.yaml | `nightshift/` in project files, one per project | orchestrator | `schemas/config/nightshift.schema.json` |
| type.yaml | the master repo `types/<type>/`, pinned per factory in `factories/<name>/type/` | the master repo's PRs; copied in by `/factory new` and `update type` | `schemas/config/factory-type.schema.json` |
| factory.yaml | `factories/<name>/` | orchestrator | `schemas/config/factory.schema.json` |
| type.lock.yaml | `factories/<name>/` | orchestrator | `schemas/config/type-lock.schema.json` |

The fields a type and a factory share are defined once, in `schemas/config/definition.schema.json`. `common.schema.json` holds the small shared pieces (names, durations, clock times, service roles, setup steps, checks).

The **effective definition** of a factory is its pinned type with factory.yaml combined on top by the merge rules below. Every rule (the validator's checks, POLICY.md, what a lead may do) reads the effective definition, never the yaml text.

## nightshift.yaml

| Field | Required | Meaning |
|---|---|---|
| `skill` | yes | Core skill name and version, e.g. `nightshift-core 0.1`. The orchestrator checks the major version on every wake. |
| `time_zone` | yes | IANA zone. Every clock time and schedule uses it. |
| `models` | yes | `default` for any agent that names none; `reviewer` is what `different-from-worker` means; `known` lists every model name agents may use (default `[opus, sonnet, haiku, fable]`, the one place the core names a vendor's models). The validator refuses any other name, and `default` and `reviewer` must be in it. |
| `threads_max` | yes | Transitory threads at once for the whole project. Standing threads (one lead per area, the steward) are not counted. |
| `incident_slots` | yes | Of `threads_max`, how many stay free for incidents. |
| `steward` | yes | The steward's daily run (HH:MM). Must come before `daily_report`. |
| `steward_requests_per_run` | no | The most new requests one steward run files, default 5. Flags about one source (one message or one card) share one request; past the cap, the rest share one summary request (topic `steward-more`), filed by the first run over the cap and joined by later runs while it is open, never edited; its question holds no count and points to the steward's newest report (`steward/latest.json`), which lists every flag. Once nothing is over the cap, the report's `summary_done` names that request for the orchestrator to withdraw. Lowering it is a tightening; raising it is a loosening, a change the owner approves (`down`). |
| `factories` | yes | The project's factory names. |
| `repos` | no | Short names of the project's own repos. |
| `repo_settings` | no | Per repo in `repos`: `address` (its address in the code host's own form, such as owner/name) and `visibility` (`public` or `private`), both required. Every factory that works in the repo reads them. On a `public` repo nothing watches PRs (a merge waiting on the owner is an R-numbered to-do the lead checks with `code pr-state`), and everything pushed is visible to anyone. |
| `services` | no | The adapter behind each service role: `host`, `code_host`, `uptime`, `task_store`, `other_model`. A string is the adapter name, `null` is "not chosen yet", an object adds the adapter's options, such as the task store's `home` and `confirm` (below). Keys are roles, never providers. |
| `commit_author` | when a code host is used | Name and the code host's noreply address. Never a private email. Agent commits add `Nightshift-Run` and `Nightshift-Role` trailers. |
| `request_expiry` | no | How long a request or card to the owner stays open. Default `7d`. |
| `stage_wait_limits` | no | Per stage (`in`, `triage`, `queue`, `plan`, `build`, `review`, `waiting_on_owner`): how long work may wait before it shows as stuck. Defaults 5m, 5m, 2h, 4h, 4h, 2h, 4h. A factory may set its own. |
| `daily_report` | no | When the steward generates the daily report (HH:MM), after its daily run (roles/steward.md). |
| `weekly_review` | no | When the steward generates the weekly review (`Mon 09:00`: day and HH:MM). |
| `triage` | no | Stage 2. Defined now so the format only gains fields later. |
| `relay` | no | The relay agents read and outside events come in through (S13): see "The relay block" below. |

### The relay block

```yaml
relay:
  version: 0.1.0                     # relay/VERSION of the copy deployed; relay health reports the deployed one
  url: https://relay.example.invalid # https only
  routes: [health, keys, uptime]     # the routes the deployed route table serves
```

`routes` holds `health`, `keys` and `uptime` always, and may add the reserved host routes `status`, `deploys`, `logs`, `rollback` and `promote` (S15), which answer "not built" until then. The validator refuses a block without one of the three, with a route the relay doesn't have, or with a url that isn't one https address; and every route a `via: relay` tool lists, or a `tool:route` grant names, must be in `routes`. A reserved route counts as present, with a note that it isn't built.

**Route tokens.** Each route's token is the secret `${RELAY_<ROUTE>_TOKEN}`: `${RELAY_HEALTH_TOKEN}`, `${RELAY_KEYS_TOKEN}`, `${RELAY_UPTIME_TOKEN}`. The relay's route table (`schemas/config/relay-routes.schema.json`) names it by that name, its value lives only in the relay platform's secret store, and a role granted the route has the same name set in its environment, where `ns.py relay` reads it (docs/cli.md, "relay"). Neither file holds a value.

### The task store's options

```yaml
services:
  task_store:
    adapter: <name>        # an adapter with a local database (docs/adapters.md, "A store with a local database")
    home: project_files    # the default: one store per factory, in factories/<name>/task-store/
    confirm: second_session  # the default; or wait_15s
```

- `home` is `project_files` (the default) or the name of a repo in `repos`, which keeps the store in that repo instead. The validator refuses a repo home that isn't in `repos`, or whose `repo_settings` visibility is `public`, since the store would publish the tasks.
- `confirm` is when a write counts as done: `second_session` (the default, the owner's choice), once the orchestrator or the steward has read its save back from another container, else "saved, not confirmed" after 2 minutes; or `wait_15s`, after a 15-second wait that narrows the few seconds a closed file takes to reach other containers but doesn't close them. docs/adapters.md describes both once, with their cost.

## Factory type (type.yaml)

A type is a reusable factory: its defaults for every shared field, plus fields only a type sets:

| Type-only field | Meaning |
|---|---|
| `type`, `version`, `description` | Name, version and one line. |
| `skill_major` | The core skill major version the type is written for. |
| `services` | Service roles it uses (`required`, `optional`). Setup to-dos are built only from these and from the triggers in use. |
| `plan_home` | Where plans live and what approves them: `{where: repo, path: "docs/plans/{slug}/", approved_by: merge}` or `{where: project_files, path: "factories/{factory}/plans/{slug}/", approved_by: card}`. `approved_by: merge` needs `where: repo`, a repo in every area's scope, and a tool whose service role has a `merge` operation (the validator's `plan-home` rule), or the plan could never be approved. `approved_by: card` needs `where: project_files` and a path under `factories/{factory}/plans/`, where `plan freeze` makes each frozen `v<N>/` (docs/formats.md, "Plans approved on a card"). |
| `task_kinds` | Optional. Task kinds the type adds to the six every work plan has (docs/plan-tasks.md), such as `draft` for a content type. It can't remove the base ones. `tasks from-plan` accepts these in the `kind` column for this factory's plans. |
| `principle_pack` | File in the type with its principles, each with an id. |
| `registry` | File in the type that tightens core effect entries (see Effect registry). |
| `setup` | Extra to-dos, keyed `service:<role>`, `trigger:<kind>` or `tool:<name>` (a `tools` entry, such as a connector that needs a sign-in), raised only when that service, trigger or tool is used. |

A type must also give `mode`, `lifetime`, `agents`, `areas`, `envelope`, `actions` and `triggers`, so every factory starts from a complete definition. Role files sit in the type's `roles/` and are named by `agents.<name>.role_file`. Each agent's `kind` is its generic role kind as docs/formats.md defines it; a factory holds only `lead`, `worker` and `reviewer` (the orchestrator's helpers are project-level). Rules key on the kind, never on the agent's name.

## Factory (factory.yaml)

Only `factory` (its name) is required. Every other field is an override of the type's value. The type's name and version are not repeated here: they come from type.lock.yaml, so there is one source. Type-only fields can't appear; changing them means a new type version and `/factory <name> update type`.

Shared fields (both files): `mode`, `lifetime`, `ends_when`, `scope`, `goals`, `guardrails`, `areas`, `envelope`, `approvals_waiting_max`, `asks_per_day`, `proposals_per_week`, `auto_after`, `lessons`, `stage_wait_limits`, `tools`, `agents`, `actions`, `triggers`, `intake`, `out_of_scope`, `targets`, `provides`, `incident`. Their meaning is in each field's `description` in `definition.schema.json`.

Some points worth stating here:

- `scope`, and each area's `scope`, is a map from a **place** to path patterns in it. A place is a repo name from nightshift.yaml `repos`, or a tool name from `tools` (a Drive folder tree, a calendar, a design space), so a factory with no repo states its scope the same way: `drive: ["Content/**"]`. Paths are glob patterns in that place's own path form. Two scopes overlap only where they share a place, after a tool place is resolved to its connector or service role, and a pattern in each can match the same path. A calendar belongs to its factory, so a calendar's name in two factories is no overlap (docs/adapters.md, "calendar"). The validator checks overlap between areas inside a factory and across factories, and that each area's scope lies inside the factory's.

- `tools` entries name either a service `role` (reached through the adapter that nightshift.yaml names, unless `adapter` is set) or an account `connector`. Credentials are named by kind (`secret: network`), never stored. A role gets a tool by name, or one relay route as `tool:route` (the tool's `via: relay`; the route must be one its `routes` and nightshift.yaml's relay block list).
- `auto_after` (`runs`, default 10; `days`, default 30) is when the steward proposes moving an action to auto (docs/formats.md, "Moving an action to auto"). `runs` is `replace`: a lower count is a loosening, so any change to it needs the owner. `days` is `down`: a shorter window tightens. `proposals_per_week` (default 5, `down`) caps the work proposals the steward files for the factory in a week.
- A tool's `options` are settings its adapter reads, named in that adapter's section of docs/adapters.md (for a code host, `base_branch`: the branch each repo's PRs go into). They keep role-specific settings out of the shared definition, so a factory with no code host never carries a branch. Any change to them needs the owner.
- The validator checks `repo_settings` (every key is in `repos`; every repo in the scope of a factory with a tool whose service role needs repo settings has an entry) and `options` (only names the tool's service role declares; a repo-keyed option such as `base_branch` names only repos in the factory's scope). Both are read from annotations on the role's schema in `schemas/adapters/`: `x-repo-settings: true` and `x-tool-options` (each option, with `keys: repo` when its keys are repos), so a new role or option needs no code.
- `actions` names effect types from the registry, each `auto` or `approval`. Anything not listed needs approval.
- `triggers` kinds are `request`, `hand-off`, `schedule`, `alert`, `deploy`. Switching a trigger off tightens, except a safety check, which loosens: the items schema marks those with `x-safety` (a map from a field to its safety values; today `kind: [alert]`). A schedule's `cron` must start with `CRON_TZ=<zone>`. The platform may create a task switched on and start it a few minutes late; both are expected (commands/factory.md, the `schedules-off` and `schedules-on` steps). A trigger declared but switched off has `enabled: false` (not `off`: YAML reads `on` and `off` as booleans).
- A trigger or an intake entry may name its `area`, whose lead it wakes; with one area it stays unset.
- `intake.from` uses `owner`, `orchestrator`, `factory:<name>` or `source:<service role>`, never a person's name.
- `targets` are what checks read outside (a site, a preview, a profile). The type names them; the factory gives addresses. Each goes on the network allowlist.
- `effect_settings` holds settings of one effect from the registry, by its name, kept out of the shared definition. Only `rollback_previous` has one so far, `rollback_window`: an auto rollback runs only if the failure began within this time after the newest deploy. The default is 30 minutes, and it is `down`, so a factory may only shorten its type's window. `incident.rollback_window`, the older place for the same setting, is still read, so no definition breaks; when both are set the shorter wins. A factory whose window from either key is longer than its type's is refused: `config validate` reports it under `auto-effects`, and `host precheck` exits 3 (docs/cli.md, "host").

## Merge rules

How factory.yaml combines with the type, and which way is a tightening, is written on each field in the schema as `x-merge`. Nothing about direction is kept in code by field name, so a new field only needs its annotation.

| `x-merge` | How the factory value combines | Tightening | Loosening |
|---|---|---|---|
| `replace` | replaces the type's value | none: any change needs the owner | any change |
| `down` | replaces (numbers and durations) | lower | higher than the type: allowed only with approval, and listed in POLICY.md as an exception |
| `order` | replaces; `x-order` lists values loosest first | a later value | an earlier value |
| `shrink` | replaces (lists, or map keys) | removing entries | adding entries |
| `grow` | replaces (lists of checks or guardrails) | adding entries | removing entries |
| `merge` | an object combined key by key, each child by its own rule | by children | by children |

In a `merge` map, a factory value of `null` leaves out a key the type has, such as `agents: {dev-lead: null, web-lead: {...}}` for a second factory whose lead has its own name. A `null` for a key the type doesn't have is refused.

For maps (`scope`, `tools`, `agents`, `actions`), `x-keys` says what adding or removing a key means: `shrink` (removing tightens, adding loosens), `fixed` (both loosen: removing a reviewer weakens checks), or `order` (a missing key counts as its `x-missing` value; for actions that is `approval`, so removing an action or listing it as approval tightens, and adding an auto action loosens).

nightshift.yaml carries the same annotations, so a change to project settings is judged the same way: `threads_max` and `triage.at_once` are `down`, `repos` and `models.known` are `shrink`, `models` and `triage` are `merge`, and every other field is `replace` (any change needs the owner).

A change that mixes directions is a loosening. These annotations are the field-level part of the spec's fixed tighten list (lower limits, fewer auto actions or tools, an extra check). Changes that are not a field diff (a pause, an edit to principles.md or a policy doc, a new executor or undo for an effect) are classified by the change classifier's own list. Anything unlisted is a loosening.

## Type lock

`type.lock.yaml` records the type name, version, source (repo, commit, optional tag), the id of the change record that wrote it, any principle ids the project leaves out with a reason, and `hash`: the tree hash of `type/` from `ns.py hash --tree` (docs/cli.md), 64 lowercase hex with no prefix, like every hash in nightshift. The validator recomputes it and refuses a mismatch.

## Effect registry

`registry/effect.schema.json` describes one effect type; the core entries are `registry/effects/<name>.yaml` (in the core: `merge_code_pr`, `env_var_change` and `other_model_request`). The generic effect steps read only these fields: `through` and `executor.operation` (what acts: a service role's adapter operation, or a connector, named as `tools` name them; null for an effect done by hand), `pre_check`, `key`, `search` (the adapter operation that finds an effect by key after a crash, or null: then never retry, ask the owner), `verified_when`, `verifiable`, `undo`, `checker` (never the agent that acted), `release_kind`, `may_duplicate`, `never_auto`.

**A key names one effect, not the object it acts on.** The fields in `key` must tell this occurrence apart from every later effect of the same type on the same object, because a key that was done once is refused for good and an open one blocks its key. So a key adds what makes one occurrence unique: a commit (`merge_code_pr`: `repo`, `pr` and `head_commit`, so two repos never share a key, new commits make a new merge, and a revert is a new PR), or the request that asked for it (`env_var_change`: `variable`, `target` and `request`, so the same variable can be changed again and its undo is its own effect). The key is put inside the effect where the service allows, so `search` can find it.

A core entry applies to a factory only when the factory may use the service role it acts on: its `service` field, else `through.role` (the type's `services`, required or optional, or a `tools` entry's role). So a factory with no code host has no `merge_code_pr`, and one that may use no host has no `env_var_change`. An entry with neither applies to every factory.

`release_kind` is an open name (`deploy`, `rollback`, `post`, `email`, `store`, or `none`), so a new kind of work needs no schema change. Whether one run of an effect is a release is read from its done evidence, not from the entry: a merge whose evidence holds a deploy is a deploy release; a merge into a repo that doesn't deploy has none.

The approval-author check, the policy hash and the content hash run for every effect, so entries don't list them. An entry that may ever be auto must have an undo and a way to verify. A type's registry file (`$defs/type_registry`) holds two things. Under a core name, it may only tighten that entry: add `pre_check` or `verified_when` checks, or set `never_auto: true`. Under a name the core doesn't have, it holds a full entry, so a type brings its own kinds of work (a content type's `publish_post`) without the core registry growing. A name is defined once: a full entry may not reuse a core name, and the validator refuses a duplicate. `after` lists what follows a done effect (such as a freeze announcement and a to-do after a rollback).

## Setup to-dos

`/factory init` and `/factory new` raise to-dos built only from what is used: each used service role's adapter brings its `setup` steps, and the type's `setup` adds steps per used service or trigger. Each step has an `id`, `text` and a `done_check`. Project-level steps (the project instructions lines, the network allowlist entries from `targets` and adapters) are raised by `/factory init` itself.

## YAML subset

Config files use the YAML subset that docs/formats.md defines for records; that is the one definition, so ns.py has one stdlib parser. The fixtures and registry entries here are written stricter (block maps only, durations and versions quoted), and `test_yaml_stays_in_the_subset` keeps them so.

## For validator authors

The schemas use a small subset of JSON Schema 2020-12 so that a stdlib validator can check them: `type`, `properties`, `required`, `additionalProperties`, `propertyNames`, `items`, `minItems`, `maxItems`, `uniqueItems`, `contains`, `enum`, `const`, `pattern`, `minimum`, `maximum`, `minLength`, `maxLength`, `minProperties`, `maxProperties`, `oneOf`, `anyOf`, and `$ref` to a `$defs` entry in the same file or in another file by relative path. Time stamps and record ids use patterns, not `format`. Each `$id` mirrors its path under `https://schemas.nightshift.invalid/` (a domain that never resolves), so a relative `$ref` is the file path. `x-merge`, `x-order`, `x-keys`, `x-missing`, `x-safety`, `x-repo-settings`, `x-tool-options` and `default` are annotations a validator ignores.

Config is strict (`additionalProperties: false`) so a typo fails. Within a major version, fields are only ever added.

Tests: `tests/config/` validates the spec's examples (the website factory, nightshift.yaml, the three-factory tools table as factory.yaml files, the first host adapter) and one failing fixture per rule. They need pyyaml and jsonschema, which are test-only.
