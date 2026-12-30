# Genericity check (T16)

Does the finished core work for a factory that isn't about code? This file answers that for two sketches, a content factory and a website factory, checked against the core as merged after T1 to T14.

**Result: one gap blocks the release, and it is in the development path, not in the sketches.** The steward's commit check can't read any repo (gap 3). Nothing in the core stops a content or a website factory from being written: both sketches pass every schema and the validator next to the real development type, and a post published by hand goes through the same effect steps as a merge. Six smaller gaps are listed with a fix each. None of them blocks the release.

## What was checked

| Part | How |
|---|---|
| `types/_sketches/content.yaml` | A factory with no repo and no code host: its places are connectors, its plans live in project files, the owner publishes by hand. It brings two effect types of its own. |
| `types/_sketches/website.yaml` | A factory on its own repo with a host and an uptime service: one auto action (rollback), alert and deploy triggers, three effect types of its own. |
| `tests/sketches/` | Lays both sketches out as one made-up project with the real development type (three factories) and runs the core on it. 11 tests pass; 3 are marked as expected failures, one per gap that a test can show. |

Each sketch holds a type, the type's own registry, its principle ids and one project's factory.yaml in one file. They are not types to install: role files and principle texts are left out. All names in them are made up.

## The scenarios

Six scenarios from the design, walked against the core. "Run" means a test in `tests/sketches/` does it; "paper" means the text and formats were read, because the step is a thread's judgement or belongs to stage 2.

| # | Scenario | How the core carries it | Checked | Result |
|---|---|---|---|---|
| 2 | Automatic website change, the owner merges | The website type lists `merge_content_pr: approval` as its own effect type; the lead plans inside its envelope (roles/lead.md); the reviewer checks one fixed commit; the merge is the owner's step, recorded with `effect done-by-owner`. An auto action (`rollback_previous`) passes the generic pre-check on its policy hash and stops only at the host adapter, which is stage 2. Counting verified runs to propose "auto" is the steward's `counts_per_action`. | Run: the auto intent. Paper: the rest | Works. The host and uptime adapters are stage 2, as planned |
| 3 | Site outage at night | An alert is an intake record with `source.kind: relay`, the relay's fixed fields and a `severity`; the type's `incident.urgent_alerts` says whether it goes to the lead or the queue; the orchestrator files it and wakes the area's lead; a rollback is an effect with a key, a pre-check and a search. | Paper | The formats hold it. The relay, triage and incident files are stage 2 |
| 6 | Hand-off between factories | A task's `depends` names `<factory>:<name>` from the other factory's `provides`, checked by the validator; the waiting lead links its task in the one task store; the orchestrator writes the `hand-off` event. A lead can't write another factory's tasks. | Run | Works, with gap 4 for `touches` |
| 8 | Content factory misses its goal | Goals are in the definition and merge by `replace`, so any change to one is a loosening that needs the owner. The lead records `goal_readings` in its run record and `goals` in `status.json`. The weekly review that shows the gap is stage 2. | Paper, and the policy output | Works for the core's part |
| 22 | A connector's sign-in expires | The worker reports `blocked: tool:<name>:auth`; the orchestrator records it with `status tool-result` under the tool's name and raises one `todo` with a topic, so a second report joins it. No adapter is involved. | Run: the tool state. Paper: the to-do | Works, with gap 5 |
| 30 | A week with the owner away | Past `approvals_waiting_max`, new requests queue with no number; the lead starts no plan that ends in an approval; expiry writes an `expired` event and nothing is approved by silence. | Run: the queue. Paper: expiry | Works |

One more walk, because it is the hardest case for a core built around merges: **a post published by hand**. The request, the R-number, the owner's approval, the intent (written by the orchestrator, because the registry says only the owner does the step), `done-by-owner` citing the owner's message, and a check by the reviewer citing the live address all run with no adapter, no repo and no code host. The lead is refused both as executor and as checker. This is a test.

## Gaps, each with a fix task

| # | Gap | Where | Fix | Blocks the release |
|---|---|---|---|---|
| 1 | A type can declare setup to-dos only for `service:<role>` and `trigger:<kind>`. A factory that works through connectors can't declare "sign in to the design tool". | `schemas/config/common.schema.json` (`setup` keys), `nslib/setup_todos.py` | Allow `tool:<name>` as a key, raised when the factory's `tools` has that name, whatever is behind it. | No |
| 2 | The core registry holds two effect types about code and hosting (`merge_code_pr`, `env_var_change`), and every factory inherits them. A content factory's POLICY.md lists "merge a pull request: approval". | `registry/effects/`, `nslib/effective.py`, `nslib/policy.py` | Apply a core entry to a factory only when the factory has a tool with the entry's `through.role`. No entry moves, and the development type is unchanged. | No |
| 3 | The steward's `commits` check passes a repo's short name to the code host, which needs its address, so the check fails for every repo ("repo must be owner/name"). It also reads only the default branch, while a factory's merges go into `tools.<name>.options.base_branch`. T13 was built before T14 added `repo_settings` and that option. | `nslib/steward.py` (`code_repos`, `check_commits`), roles/steward.md | Read `address` from nightshift.yaml `repo_settings` and check each factory's base branch for the repo (the default branch when unset). A repo with no `repo_settings` entry is a flag. | **Yes**: the first real factory is a development factory on a non-default base branch, and its steward would flag every run and compare nothing |
| 4 | A task's `touches` are bare paths. In a factory whose scope has more than one place (two connectors, or two repos) a path doesn't say which place it is in, and nothing compares `touches` with the area's scope. | docs/plan-tasks.md, `adapters/task_store/files/from_plan.py` | Let an entry be `<place>:<path>`, required when the scope has more than one place, and have `tasks from-plan` refuse a touch outside the area's scope. The sketch test already writes `drive:Content/...`, which the overlap check treats as a plain path. | No |
| 5 | `status/tools.json` is keyed by a factory's tool name, so two factories that both call a tool `code` or `tasks` share one entry, and two different connectors given the same name would too. A connector entry also doesn't say which connector it is. | `nslib/status.py` (`tools.json`), `schemas/records/tools.json` | Key entries by what is behind the tool (the service role, or `connector:<name>`), and list the factory tool names that use it. | No |
| 6 | Service roles are a closed list of five in the schema. A new kind of outside service reached by an adapter (a publisher, a mailer) needs a schema change, while a new adapter for a known role doesn't. | `schemas/config/common.schema.json` (`service_role`), docs/adapters.md | Read the roles from `schemas/adapters/<role>.schema.json`, so adding a role is adding its interface file and its section in docs/adapters.md. | No, stage 2 |
| 7 | Two record fields are named after a code host object: `source.kind: pr` and `plan_prs` in `status/waiting.json`. They follow the spec. A plan or approval that the owner gives by a step in another kind of service can't be cited the same way. | `schemas/records/common.json`, `schemas/records/waiting.json`, `nslib/status.py`, `nslib/ledger.py` | Decide with the spec's owner before changing: a generic source for "the owner's step in an outside service" (service role, object id, version), with `pr` kept as the code host's form. Until then a non-code factory uses `card`, `message` and `url`, which cover the sketches. | No |

Carried from the wave 1 gate and still open for stage 2: `incident.rollback_window` is one effect's setting kept in the shared definition (S15 moves it to per-effect settings).

A trivial one for the same fix thread: the example in `schemas/records/intake.json` links to a code host by name. Use an `example.com` address.

## What in the core names code, a repo or a code host

Outside `adapters/` and `types/development/`, searched in the skill's text, the docs, the schemas, the registry and the scripts.

**Kept, because it is written by role or is optional:**

- nightshift.yaml `repos`, `repo_settings` and `commit_author`: optional, used only when a factory has a code host. The content sketch's project needs none of them.
- The steward's `commits` check and the `pr` branch of its `approvals` check: they run only for a factory that declares the `code_host` role, through adapter operations, and are skipped with a note otherwise (tested).
- `plan_home.approved_by: merge` and `for: merge`: one of two ways to approve a plan, chosen by the type. The other, a card on a plan in project files, is what the content sketch uses.
- `docs/adapters.md` and `docs/cli.md` name the one code host adapter the core ships, as a pointer to its folder.
- `nslib/secrets.py` holds token patterns of named providers. A secret scan has to.
- `nslib/apply.py` reads a type's source repo and commit from the master repo's own checkout. That is about where nightshift's types come from, not about a factory's work, and `type_source` covers a folder that isn't a checkout.
- checkpoint.md and roles/orchestrator.md mention a repo's CLAUDE.md, each time as "where a role works in a repo".
- Examples in docs/formats.md and the record schemas often use a merge. They are examples.

**Not kept:** gaps 2, 3 and 7 above.

**A platform assumption, noted but not a gap:** `agents set` accepts only thread ids of the platform's own form. Nightshift runs on one platform, so this stays until a second one exists.

## Observations for type authors

- A type can't name another factory in `intake.from`, because factory names belong to the project. The factory.yaml adds `factory:<name>` sources. Both sketches do this.
- Two factories that take the same intake kind from the same source must mark one primary. Types should use their own intake kinds (`post-request`, `site-change`), so a project with several factories validates without overrides.
- Strings in config must stay on one line: the core's YAML subset has no folded strings.
