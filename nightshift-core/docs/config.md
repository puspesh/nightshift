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
| `models` | yes | `default` for any agent that names none; `reviewer` is what `different-from-worker` means. |
| `threads_max` | yes | Transitory threads at once for the whole project. Standing threads (one lead per area, the steward) are not counted. |
| `incident_slots` | yes | Of `threads_max`, how many stay free for incidents. |
| `steward` | yes | The steward's daily run (HH:MM). Must come before `daily_report`. |
| `factories` | yes | The project's factory names. |
| `repos` | no | Short names of the project's own repos. |
| `services` | no | The adapter behind each service role: `host`, `code_host`, `uptime`, `task_store`, `other_model`. A string is the adapter name, `null` is "not chosen yet", an object adds options such as `home` (the repo that holds a git-backed task store). Keys are roles, never providers. |
| `commit_author` | when a code host is used | Name and the code host's noreply address. Never a private email. Agent commits add `Nightshift-Run` and `Nightshift-Role` trailers. |
| `request_expiry` | no | How long a request or card to the owner stays open. Default `7d`. |
| `stage_wait_limits` | no | Per stage (`in`, `triage`, `queue`, `plan`, `build`, `review`, `waiting_on_you`): how long work may wait before it shows as stuck. Defaults 5m, 5m, 2h, 4h, 4h, 2h, 4h. A factory may set its own. |
| `daily_report`, `weekly_review`, `triage`, `relay` | no | Stage 2. Defined now so the format only gains fields later. |

## Factory type (type.yaml)

A type is a reusable factory: its defaults for every shared field, plus fields only a type sets:

| Type-only field | Meaning |
|---|---|
| `type`, `version`, `description` | Name, version and one line. |
| `skill_major` | The core skill major version the type is written for. |
| `services` | Service roles it uses (`required`, `optional`). Setup to-dos are built only from these and from the triggers in use. |
| `plan_home` | Where plans live and what approves them: `{where: repo, path: "docs/plans/{slug}/", approved_by: merge}` or `{where: project_files, path: "plans/{slug}/v{version}/", approved_by: card}`. |
| `principle_pack` | File in the type with its principles, each with an id. |
| `registry` | File in the type that tightens core effect entries (see Effect registry). |
| `setup` | Extra to-dos, keyed `service:<role>` or `trigger:<kind>`, raised only when that service or trigger is used. |

A type must also give `mode`, `lifetime`, `agents`, `areas`, `envelope`, `actions` and `triggers`, so every factory starts from a complete definition. Role files sit in the type's `roles/` and are named by `agents.<name>.role_file`; each extends the generic `lead`, `worker` or `reviewer` role.

## Factory (factory.yaml)

Only `factory` (its name) is required. Every other field is an override of the type's value. The type's name and version are not repeated here: they come from type.lock.yaml, so there is one source. Type-only fields can't appear; changing them means a new type version and `/factory <name> update type`.

Shared fields (both files): `mode`, `lifetime`, `ends_when`, `scope`, `goals`, `guardrails`, `areas`, `envelope`, `approvals_waiting_max`, `asks_per_day`, `lessons`, `stage_wait_limits`, `tools`, `agents`, `actions`, `triggers`, `intake`, `out_of_scope`, `targets`, `provides`, `incident`. Their meaning is in each field's `description` in `definition.schema.json`.

Some points worth stating here:

- `tools` entries name either a service `role` (reached through the adapter that nightshift.yaml names, unless `adapter` is set) or an account `connector`. Credentials are named by kind (`secret: network`), never stored. A role gets a tool by name, or one relay route as `tool:route`.
- `actions` names effect types from the registry, each `auto` or `approval`. Anything not listed needs approval.
- `triggers` kinds are `request`, `handoff`, `schedule`, `alert`, `deploy`. A schedule's `cron` must start with `CRON_TZ=<zone>`. A trigger declared but switched off has `enabled: false` (not `off`: YAML reads `on` and `off` as booleans).
- `intake.from` uses `owner`, `orchestrator`, `factory:<name>` or `source:<service role>`, never a person's name.
- `targets` are what checks read outside (a site, a preview, a profile). The type names them; the factory gives addresses. Each goes on the network allowlist.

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

For maps (`tools`, `agents`, `actions`), `x-keys` says what adding or removing a key means: `shrink` (removing tightens, adding loosens), `fixed` (both loosen: removing a reviewer weakens checks), or `order` (a missing key counts as its `x-missing` value; for actions that is `approval`, so removing an action or listing it as approval tightens, and adding an auto action loosens).

A change that mixes directions is a loosening. These annotations are the field-level part of the spec's fixed tighten list (lower limits, fewer auto actions or tools, an extra check). Changes that are not a field diff (a pause, an edit to principles.md or a policy doc, a new executor or undo for an effect) are classified by the change classifier's own list. Anything unlisted is a loosening.

## Type lock

`type.lock.yaml` records the type name, version, source (repo, commit, optional tag), the change that wrote it, any principle ids the project leaves out with a reason, and `hash`. The hash is a tree hash of `type/`:

1. List every file under `type/` by its path relative to `type/`, with `/` separators, sorted by byte order.
2. For each, write `<path>\n<file hash>\n`, where the file hash is the hex digest from nslib's one hashing function over that file.
3. sha256 of the whole text, written `sha256:<hex>`.

The validator recomputes it and refuses a mismatch.

## Effect registry

`registry/effect.schema.json` describes one effect type; the core entries are `registry/effects/<name>.yaml` (in the core: `merge_code_pr` and `env_var_change`). The generic effect steps read only these fields: `service` and `executor.operation` (which adapter operation acts), `pre_check`, `key`, `search` (the adapter operation that finds an effect by key after a crash, or null: then never retry, ask the owner), `verified_when`, `verifiable`, `undo`, `checker` (never the agent that acted), `release_kind`, `may_duplicate`, `never_auto`.

The approval-author check, the policy hash and the content hash run for every effect, so entries don't list them. An entry that may ever be auto must have an undo and a way to verify. A type's `registry.yaml` may only tighten core entries: add `pre_check` or `verified_when` checks, or set `never_auto: true` (`$defs/override`). Adding an effect type is a new file here plus its adapter operations.

## Setup to-dos

`/factory init` and `/factory new` raise to-dos built only from what is used: each used service role's adapter brings its `setup` steps, and the type's `setup` adds steps per used service or trigger. Each step has an `id`, `text` and a `done_check`. Project-level steps (the project instructions lines, the network allowlist entries from `targets` and adapters) are raised by `/factory init` itself.

## For validator authors

The schemas use a small subset of JSON Schema 2020-12 so that a stdlib validator can check them: `type`, `properties`, `required`, `additionalProperties`, `propertyNames`, `items`, `minItems`, `maxItems`, `uniqueItems`, `contains`, `enum`, `const`, `pattern`, `minimum`, `maximum`, `minLength`, `oneOf`, `anyOf`, `format: date-time`, and `$ref` to a `$defs` entry in the same file or in another file by relative path. Each `$id` mirrors its path under `https://schemas.nightshift.invalid/` (a domain that never resolves), so a relative `$ref` is the file path. `x-merge`, `x-order`, `x-keys`, `x-missing` and `default` are annotations a validator ignores.

Config is strict (`additionalProperties: false`) so a typo fails. Within a major version, fields are only ever added.

Tests: `tests/config/` validates the spec's examples (the website factory, nightshift.yaml, the three-factory tools table as factory.yaml files, the first host adapter) and one failing fixture per rule. They need pyyaml and jsonschema, which are test-only.
