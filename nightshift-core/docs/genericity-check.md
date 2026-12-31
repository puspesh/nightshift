# Genericity check (T16)

Does the finished core work for a factory that isn't about code? This file answers that for two sketches, a content factory and a website factory, checked against the core as merged after T1 to T14.

**Result: one gap blocks the release, and it is in the development path, not in the sketches.** The steward can't read any repo: its commit check fails and its check of approvals given by a merge is silently skipped (gap 3). Nothing in the core stops a content or a website factory from being written: both sketches pass every schema and the validator next to the real development type, and a post published by hand goes through the same effect steps as a merge. Seven smaller gaps are listed with a fix each. None of them blocks the release.

## What was checked

| Part | How |
|---|---|
| `types/content/` (was the sketch `types/_sketches/content.yaml`) | A factory with no repo and no code host: its places are connectors, its plans live in project files, the owner publishes by hand. It brings two effect types of its own. |
| `types/_sketches/website.yaml` | A factory on its own repo with a host and an uptime service: one auto action (rollback), alert and deploy triggers, three effect types of its own. |
| `tests/sketches/` | Lays the content type (with a made-up factory file) and the website sketch out as one made-up project with the real development type (three factories) and runs the core on it. 11 tests pass; 5 are marked as expected failures, each showing a gap below. |

The content sketch was replaced by the real type `types/content/` (content-type T3); the checks below that name it now run against that type plus a made-up factory file.

Each sketch holds a type, the type's own registry, its principle ids and one project's factory.yaml in one file. They are not types to install: role files and principle texts are left out. All names in them are made up.

## The scenarios

Six scenarios from the design, walked against the core. "Run" means a test in `tests/sketches/` does it; "paper" means the text and formats were read, because the step is a thread's judgement or belongs to stage 2.

| # | Scenario | How the core carries it | Checked | Result |
|---|---|---|---|---|
| 2 | Automatic website change, the owner merges | The website type lists `merge_content_pr: approval` as its own effect type, so a content merge starts as an approval and the owner merges. The lead plans inside its envelope (roles/lead.md), the reviewer checks one fixed commit, the worker pushes nothing after the review, and the merge is recorded with `effect done-by-owner`. The reviewer's look at the preview and the check that the live deploy holds the change (`live-has-change`) both read the host, whose adapter is stage 2. Counting verified runs so that "auto" can be proposed is the steward's `counts_per_action`. | Paper | The formats and effect steps hold it. The preview and the live check wait for the host adapter |
| 3 | Site outage at night | An alert is an intake record with `source.kind: relay`, the relay's fixed fields and a `severity`; the type's `incident.urgent_alerts` says whether it goes to the lead or the queue; the orchestrator files it and wakes the area's lead. The rollback is an auto effect with a key, a pre-check and a search: its intent passes the generic checks on the policy hash and stops only at the host adapter. | Run: the rollback intent. Paper: the rest | The formats hold it. The relay, triage, incident files and the host adapter are stage 2 |
| 6 | Hand-off between factories | A task's `depends` names `<factory>:<name>` from the other factory's `provides`, checked by the validator. The waiting lead links its task to the other factory's task in the one task store (`tasks link --waits-on <factory>:<task>`), and can't write that factory's tasks. When the sending factory reports, the orchestrator files an intake item of kind `hand-off` and writes the `hand-off` ledger event. | Run: the plan, the link, the refusal, the intake item and the event. Paper: the orchestrator's choice of link | Works, with gap 4 |
| 8 | Content factory misses its goal | Goals are in the definition and merge by `replace`, so any change to one is a loosening that needs the owner. The lead records `goal_readings` in its run record and `goals` in `status.json`. The weekly review that shows the gap is stage 2. | Paper, and the policy output | Works for the core's part |
| 22 | A connector's sign-in expires | The worker reports `blocked: tool:<name>:auth`; the orchestrator records it with `status tool-result` under the tool's name and raises one `todo` with a topic, so a second report joins it. No adapter is involved. | Run: the tool state. Paper: the to-do and the join | Works, with gap 5 |
| 30 | A week with the owner away | Past `approvals_waiting_max`, new requests queue with no number; the lead starts no plan that ends in an approval; expiry writes an `expired` event and nothing is approved by silence. | Run: the queue. Paper: expiry | Works |

One more walk, because it is the hardest case for a core built around merges: **a post published by hand**. The request, the R-number, the owner's approval, the intent (written by the orchestrator, because the registry says only the owner does the step), `done-by-owner` citing the owner's message, and a check by the reviewer citing the live address all run with no adapter, no repo and no code host. The lead is refused both as executor and as checker. This is a test.

## Gaps, each with a fix task

| # | Gap | Where | Fix | Blocks the release |
|---|---|---|---|---|
| 1 | A type can declare setup to-dos only for `service:<role>` and `trigger:<kind>`. A factory that works through connectors can't declare "sign in to the design tool". | `schemas/config/common.schema.json` (`setup` keys), `nslib/setup_todos.py` | Allow `tool:<name>` as a key, raised when the factory's `tools` has that name, whatever is behind it. | No |
| 2 | The core registry holds two effect types about code and hosting (`merge_code_pr`, `env_var_change`), and every factory inherits them. A content factory's POLICY.md lists "merge a pull request: approval". | `registry/effects/`, `nslib/effective.py`, `nslib/policy.py` | Apply a core entry to a factory only when the factory has a tool with the entry's `through.role`. No entry moves, and the development type is unchanged. | No |
| 3 | The steward passes a repo's short name to the code host, which needs its address. Two checks break. `commits` fails for every repo ("repo must be owner/name"), and it reads only the default branch while a factory's merges go into `tools.<name>.options.base_branch`. `approvals` asks for the state of a merge the same way, the refusal is swallowed, and every approval whose source is a merge (every plan merge in the development type) goes into `to_confirm`, where nothing can confirm it, because a merge can't be read like a message. A `pr` source also names no repo, so with two repos the check tries each. T13 was built before T14 added `repo_settings` and the base branch option. | `nslib/steward.py` (`code_repos`, `check_commits`, `_pr_merged_at`), roles/steward.md | Read `address` from nightshift.yaml `repo_settings` in both checks, and check each factory's base branch for the repo (the default branch when unset). A repo with no `repo_settings` entry is a flag. A merge source that no code host can show is a flag, not something to confirm by reading. | **Yes**: the first real factory is a development factory on a non-default base branch. Its steward would flag every run, compare nothing, and never check a plan merge |
| 4 | A task's `touches` are bare paths. In a factory whose scope has more than one place (two connectors, or two repos) a path doesn't say which place it is in, and nothing compares `touches` with the area's scope. | docs/plan-tasks.md, `adapters/task_store/files/from_plan.py` | Let an entry be `<place>:<path>`, required when the scope has more than one place, and have `tasks from-plan` refuse a touch outside the area's scope. The sketch test already writes `drive:Content/...`, which the overlap check treats as a plain path. `tasks from-plan` should also refuse a `depends` on a name the other factory doesn't provide; today only `config validate` finds it afterwards. | No |
| 5 | `status/tools.json` is keyed by a factory's tool name, so two factories that both call a tool `code` or `tasks` share one entry, and two different connectors given the same name would too. A connector entry also doesn't say which connector it is. | `nslib/status.py` (`tools.json`), `schemas/records/tools.json` | Key entries by what is behind the tool (the service role, or `connector:<name>`), and list the factory tool names that use it. | No |
| 6 | Service roles are a closed list of five in the schema. A new kind of outside service reached by an adapter (a publisher, a mailer) needs a schema change, while a new adapter for a known role doesn't. The command dispatcher has the same closed list: ns.py maps `tasks` and `code` to their roles by name and lists the commands built on top (`merge-check` among them), so the stage 2 host and uptime adapters mean editing ns.py, which the plan says later tasks never do. | `schemas/config/common.schema.json` (`service_role`), `scripts/ns.py`, docs/adapters.md | Read the roles, and the adapter subcommands, from `schemas/adapters/<role>.schema.json`, so adding a role is adding its interface file and its section in docs/adapters.md. | No, stage 2 |
| 7 | Two record fields are named after a code host object: `source.kind: pr` and `plan_prs` in `status/waiting.json`. They follow the spec. A plan or approval that the owner gives by a step in another kind of service can't be cited the same way. | `schemas/records/common.json`, `schemas/records/waiting.json`, `nslib/status.py`, `nslib/ledger.py` | Decide with the spec's owner before changing: a generic source for "the owner's step in an outside service" (service role, object id, version), with `pr` kept as the code host's form. Until then a non-code factory uses `card`, `message` and `url`, which cover the sketches. | No |
| 8 | The validator accepts a plan home that can never be approved: `approved_by: merge` with `where: project_files`, or with `where: repo` in a factory that has no repo in scope and no code host. | `nslib/validate.py`, `schemas/config/factory-type.schema.json` | `approved_by: merge` needs `where: repo`, a repo in the area's scope and a tool with the `code_host` role. | No |

Fixed since (the small fixes in the work plan): gaps 1, 2, 4, 5 and 8, and the intake example, by items 10 to 15, and their tests in tests/sketches/ no longer carry an xfail mark. Gap 3 is item 9 (its own PR). Gaps 6 and 7 stay open for stage 2.

Carried from the wave 1 gate, closed by S15 (host T3): `incident.rollback_window` was one effect's setting kept in the shared definition. It is now `effect_settings.rollback_previous.rollback_window`, the effect's own setting. The old key is still read, and the shorter of the two wins (docs/config.md).

A trivial one for the same fix thread: the example in `schemas/records/intake.json` links to a code host by name. Use an `example.com` address.

## What in the core names code, a repo or a code host

Outside `adapters/` and `types/development/`, searched in the skill's text, the docs, the schemas, the registry and the scripts.

**Kept, because it is written by role or is optional:**

- nightshift.yaml `repos`, `repo_settings` and `commit_author`: optional, used only when a factory has a code host. The content factory's project needs none of them.
- The steward's `commits` check and the `pr` branch of its `approvals` check: they run only for a factory that declares the `code_host` role, through adapter operations, and are skipped with a note otherwise (tested).
- `plan_home.approved_by: merge` and `for: merge`: one of two ways to approve a plan, chosen by the type. The other, a card on a plan in project files, is what the content type uses.
- `docs/adapters.md` and `docs/cli.md` name the one code host adapter the core ships, as a pointer to its folder.
- `nslib/secrets.py` holds token patterns of named providers. A secret scan has to.
- `nslib/apply.py` reads a type's source repo and commit from the master repo's own checkout. That is about where nightshift's types come from, not about a factory's work, and `type_source` covers a folder that isn't a checkout.
- checkpoint.md and roles/orchestrator.md mention a repo's CLAUDE.md, each time as "where a role works in a repo".
- Examples in docs/formats.md and the record schemas often use a merge. They are examples.
- checkpoint.md's credit line links the outside repo its method is borrowed from, by its owner and name. It is the one outside link the core keeps: the method is borrowed, in our own words, from an MIT-licensed skill, and the line says where it came from. It names no vendor, tool or factory.

**Not kept:** gaps 2, 3 and 7 above, and the dispatcher's fixed list of adapter roles in ns.py (gap 6).

**A platform assumption, noted but not a gap:** `agents set` accepts only thread ids of the platform's own form. Nightshift runs on one platform, so this stays until a second one exists.

## Observations for type authors

- A type can't name another factory in `intake.from`, because factory names belong to the project. The factory.yaml adds `factory:<name>` sources. The content factory file and the website sketch both do this.
- Two factories that take the same intake kind from the same source must mark one primary. Types should use their own intake kinds (`post-request`, `site-change`), so a project with several factories validates without overrides.
- Strings in config must stay on one line: the core's YAML subset has no folded strings.
