# Nightshift core build: work plan (v1.1, Stage 1 approved)

> Copy for builders and reviewers. The working copy lives in the project's files; links to private documents are left out because this repo is public.

Written 30 Dec 2026 in thread "Plan the nightshift core build". Built from the spec "Nightshift as skills: design draft" (rev 305, kept in the project, not in this repo), section "Core first, then nightshift builds itself", the plan format (research/plan-format-proposal-2026-12-24.md), principles.md (P1 to P12) and research/spec-review-dispositions-2026-12-30.md. Checked by one independent reviewer subagent (6 medium, 10 low findings, none high); all are folded in below.

Nothing is built, no repo is created and no builder starts until Puspesh approves this plan and its agent plan. Puspesh sees only the short task list and agent plan; this file is the working detail for builders and reviewers.

## Approved 30 Dec 2026, with these changes (they win over the text below)

- Puspesh approved Stage 1 on a card at 17:48 SGT, with at most **6 threads at once**, reviewers included. Wave 2 therefore runs in two rounds: T4, T5, T6, T9 first (T5 and T6 set the pace for T8), then T7, T8, T10. The reviewers R1 and R2 are standing threads.
- 17:57 SGT, Puspesh: "Can you just do this in nightshift repo - new branch for now". So there is no new repo. `<master>` is **puspesh/nightshift**, which is already attached to the project. P2 and P3 fall away.
- The long-lived branch is **`nightshift-core`**, created from main by T1. It takes the place of `core-integration`. Builders branch from it and open PRs into it. Nothing goes to main, and P4 (a PR per wave to main) is paused until Puspesh says otherwise.
- Everything new lives under one folder, **`nightshift-core/`**, at the repo root. Every path in the layout table below is relative to it (for example `nightshift-core/docs/formats.md`), including README.md, CLAUDE.md and .gitignore. Nothing that already exists in the repo is changed or removed.
- Naming: the repo says "owner" where the spec says "Puspesh", for example the ledger event `done-by-owner` (set by T2).
- T17 tags and packages from the `nightshift-core` branch.
- The repo is **public**. Puspesh chose at 18:00 SGT to push there anyway. Because everything pushed is visible to anyone, files, fixtures and commit messages must hold no email address (use the GitHub noreply one), tokens, personal details, names of Puspesh's other businesses or sites, or project, thread and session ids. Use made-up examples. T1's copy of this plan in docs/plans/core/ leaves those out too. The public-repo paths apply: no PR watching.

## Goal and limits

- Goal (Puspesh, 30 Dec): build a small core by hand, switch it on in this project, then let a development factory in this project build the rest of nightshift, so it is used and tested on itself.
- Standing rule (Puspesh, 30 Dec): every solution generic across factories. Vendor names only inside adapters and the development type. No special case unless there is no better way.
- Core = exactly the spec's core list: the core skill (wake routine; /factory init, new, status, pause, resume; change path with validator), records and ledger, the eight standard actions with cards, R-numbers and typed replies, one development factory type, the task files adapter and the code host adapter (commits authored as Puspesh), schedules as fresh runs, and the steward's daily check without proposed tasks or doc edits. Plus what those need to work: the generic effect steps behind "act", POLICY.md, context/INDEX.md. Everything else is stage 2.
- Platform limits: only the orchestrator (project coordinator) starts threads; subagents are one level deep; repo hooks and settings don't load in cloud threads; project files have no history and the last write wins (one writer per file).
- Untested items don't block the core: it uses task files (not Beads), has no relay, host, alert path or other model, and every untested platform feature it touches has the spec's fallback (see the table near the end).

## Master repo layout (owned paths)

The repo name is Puspesh's call (suggested nightshift-skills); `<master>` below. Private. `skill/` = `skill/nightshift-core/`, `nslib/` = `skill/scripts/nslib/`.

| Path | Owner task |
|---|---|
| README.md, CLAUDE.md, .gitignore, tests/conftest.py, docs/plans/core/ (copy of this plan) | T1 |
| docs/cli.md (every core ns.py subcommand, args, exit codes), docs/plan-tasks.md (the work-plan task table format), nslib/__init__.py, ids.py, hashing.py | T1 |
| docs/formats.md, schemas/records/*.json (core records only) | T2 |
| docs/config.md, schemas/config/*.json, docs/adapters.md, schemas/adapters/*.json, registry/effect.schema.json, registry/effects/<name>.yaml (one file per effect) | T3 |
| skill/scripts/ns.py (table dispatcher, one module per subcommand), nslib/records.py, ledger.py, numbers.py, status.py, tests/ns/ | T4 |
| nslib/effects.py, tests/effects/ | T5 |
| nslib/effective.py, validate.py, classify.py, secrets.py, tests/validate/ | T6 |
| adapters/task_store/files/, tests/adapters/task_store/ | T7 |
| adapters/code_host/github/, tests/adapters/code_host/ | T8 |
| skill/actions.md, skill/templates/records/*.md | T9 |
| skill/roles/lead.md, worker.md, reviewer.md, skill/templates/plan/*.md, skill/probes.md, skill/checkpoint.md | T10 |
| skill/roles/orchestrator.md, skill/replies.md, skill/replacement.md, tests/orchestrator/ | T11 |
| skill/commands/factory.md, skill/roles/validator.md, nslib/apply.py, policy.py, setup_todos.py, tests/apply/ | T12 |
| skill/roles/steward.md, skill/templates/schedule-run.md, nslib/steward.py, nslib/index.py, tests/steward/ | T13 |
| types/development/** (type.yaml, roles/*.md, registry.yaml, principle pack, templates/claude-checkpoint.md) | T14 |
| skill/SKILL.md, VERSION, CHANGELOG.md, tools/package.py, tests/e2e/ | T15 |
| docs/genericity-check.md, types/_sketches/content.yaml, types/_sketches/website.yaml | T16 |

No two tasks in one wave write the same path, and later tasks never edit ns.py (T1 lists every subcommand; T4's dispatcher maps each to its own module). A gap found in a finished task's file becomes a new small fix task for a fresh builder, reviewed as usual.

## Tasks

Size: S (one sitting), M (one thread), L (one thread with subagents). Every builder is a fresh thread for one task.

### Wave 0: before building

- **P1 (Puspesh)** Approve this plan and the agent plan.
- **P2 (Puspesh)** Choose the master repo name and say "create it". The coordinator creates it private under Puspesh's account.
- **P3 (Puspesh)** Attach the repo to this project (Project settings, resources), add it to the Claude GitHub app's selected repos, and set it to merge commits only.
- **T0 Orchestrator capability probes** (coordinator, S, needs no repo). Try each and write results to research/tests/core-probes.md: post a decision card; set a reminder; run a script from a synced account skill (~/.claude/skills/synced/); start one thread on a named model and read back its model; one thread messaging another by thread id; a thread subscribing to a PR's activity and getting the merge event (once the repo exists). Results pick T11's fallbacks. Runs alongside wave 1.

### Wave 1: contracts (3 in parallel)

- **T1 Scaffold, CLI and plan-task format** (M). Layout above; CLAUDE.md for builders (cite P1 to P12 by id; merge commits only; commit author = Puspesh's noreply address with trailers `Nightshift-Run` and `Nightshift-Role`); docs/cli.md with every core subcommand (record write, ledger append, number give-out, status rebuild, effect intent/done/check, validate, effective, classify, apply and apply-resume, policy render, steward checks, index, task store calls) so wave 2 runs in parallel; docs/plan-tasks.md (task table fields: id, title, kind, touches, depends, checks, size); ids.py (role + time to the second + 4 random; refuse overwrite) and hashing.py (one sha256 function over normalized bytes). Depends: P3. Done when: tests for ids and hashing pass, the plan is in docs/plans/core/.
- **T2 Record schemas (core only)** (M). docs/formats.md and JSON schemas, each with `skill` and `written_at`, for the records the core writes: request, change, intake, ledger event (approval, asked, answer, change, hand-off, intent, done, done-by-puspesh, verified, failed, unverifiable, pending-check, withdrawn, expired), run record, task file, checkpoint, role file, brief, steward report; status files status.json, waiting.json, agents.json, schedules.json, tools.json. Stage-2 records (announcement, lesson, doc edit, incident, reports, flow.json, releases.json, seen.json) are added by their stage-2 items; formats only gain fields within a major version. Depends: P3. Done when: every schema has a filled example that validates and matches the spec appendix field for field.
- **T3 Config, registry and adapter contracts** (M). Schemas for nightshift.yaml (models, threads_max, incident slot, daily_report, steward time, commit_author, task_store, stage wait limits, skill version), factory type (roles, limits, actions, tools, triggers, targets, inputs, provides, services used, setup steps per service, plan home, principle pack), factory.yaml, type.lock.yaml; the merge rules (field replaces; numbers only down; auto lists only shrink; checks only grow); the effect schema (executor, pre-check, key, verified when, undo, checker, release kind, may-duplicate, never-auto) with core entries merge_code_pr and env_var_change; docs/adapters.md with all five role interfaces and capability schemas (only task store and code host get code in the core). Depends: P3. Done when: the spec's own examples validate (website example; the three-factory tools table written as factory.yaml).
- **Gate (R2, part 1 of T16)**: write content and website factory sketches against T2 and T3. Any field the sketches can't express is fixed before wave 2.

### Wave 2: libraries, adapters and skill text (7 in parallel)

- **T4 ns.py core library** (L). Table dispatcher; records.py (write from template with id, time, hash; required-field check; refuse overwrite); ledger.py (one file per event, ledger/<yyyy-mm>/); numbers.py (R-, L-, P-numbers via "asked" events, never reused, rebuilt from the ledger); status.py (rebuild waiting.json from requests and ledger; agents.json, schedules.json, tools.json; written_at; rewrite only on change). Python stdlib only. Depends: T1, T2. Done when: tests cover overwrite refusal, number rebuild after a simulated compaction, waiting.json rebuild.
- **T5 Effect steps** (M). effects.py driven by the registry: intent with pre-check (approval author confirmed from the cited source by id; policy hash; content hash), done or done-by-Puspesh with evidence, check by a different agent (verified, failed, unverifiable, pending with next_check_at), crash recovery (intent with no result: search by key through the adapter's search hook, else ask Puspesh), move back to approval on a failed check. Adapters plug in only their own pre-check, search and check. Depends: T1, T2, T3. Done when: each path has a fixture test, including a crash between done and log.
- **T6 Validator and change classifier** (L). effective.py (type + overrides), classify.py (tighten vs loosen by the spec's fixed list; anything unlisted = loosen), validate.py (schema; area paths not overlapping inside or across factories; provides names exist; overlapping inputs have a primary; roles, principle ids and models exist; other-model tool only for leads; every auto effect has a check and an undo; schedules name a time zone, steward before report; lock hash matches type/; action names exist in the registry), secrets.py. Depends: T1, T3. Done when: one passing and one failing fixture per rule; output embeds in a change file.
- **T7 Task files adapter** (M). The task store interface over factories/<name>/tasks/<id>.md: create, update, close, labels, cross-factory links, actor, stage mapping (ready, build, review, waiting, done, plus blocked flag), single writer = the label's lead with a lead-number check; tasks created from a work plan (docs/plan-tasks.md) with ids <slug>/v<N>/T3, splits T3.1, "superseded by vN". Depends: T1, T2, T3. Done when: those cases have tests, including refusal on a stale lead number.
- **T8 Code host adapter: GitHub** (M). Through gh REST: branch, draft PR, PR state, merge with a merge commit (only under an approval), merge check (merged commit = reviewed commit), commit log on main with trailers, search hook for effect recovery, capability declaration. Public repo: no PR watching; the merge is an R-numbered to-do. Depends: T3, T5's interface in cli.md. Done when: unit tests on recorded responses; one live read-only call on the master repo.
- **T9 Standard actions and record templates** (M). actions.md: the eight actions with use, not for, must contain, who, recorded in; the route up with one request id; answers routed by role; urgency, batching, duplicates, caps, expiry; nothing approved by silence. Announce is specified, but sending it is stage 2 (the core answers "not enabled"). templates/records/: one per T2 record. Depends: T1, T2. Done when: each action names its template and subcommand; no rule written twice (cite ids).
- **T10 Generic roles and plan format** (M). roles/lead.md, worker.md, reviewer.md that any type extends: start routine (principles, checkpoint, lead number); plan writing with the plan home the type declares; workers asked for through the orchestrator; review with max 2 rounds on a different model; no change to the reviewed artifact after review; report. templates/plan/ (design.md, work-plan.md, decisions.md), probes.md (the five probe questions), checkpoint.md (method borrowed from the context-compression skill in muratcankoylan/Agent-Skills-for-Context-Engineering, own words, credit link). Depends: T1, T2, T3. Done when: a type extends a role by adding only its own lines.

### Wave 3: the running parts (4 in parallel)

- **T11 Orchestrator** (L). roles/orchestrator.md: the wake routine in the spec's order (nightshift.yaml and checkpoint; skill version and each factory's config hash; urgent first; intake files; ledger events; status files; checkpoint), finishing a half-applied change through `apply-resume`, routing by each factory's inputs and saved routing rules, starting agents within effective limits and recording them in agents.json. replies.md: cards with hashes, typed replies with R-numbers, author check by reading the message by id, echo, T0's fallbacks. replacement.md: lead number, the one-order replacement, probes, the old thread forwards and stops. Depends: T0, T4, T5, T6, T9, T10. Done when: a dry run on fixtures walks one request, one approval and one lead replacement and leaves the right ledger and status files.
- **T12 /factory and the change path** (L). commands/factory.md: init, new <type> (one question at a time), <name> <change in words>, pause, resume, all pause, status, update type, show <id>; end and remove say "stage 2". roles/validator.md (the short validator thread). apply.py: proposal, validator, class, card with hash, apply as a repeatable checklist, resume on next wake, ledger copy of approved files. policy.py renders POLICY.md from effective rules. setup_todos.py builds Puspesh's setup to-dos from the services and triggers actually used. Init creates nightshift/, moves principles.md in (with the three v0 differences from the spec, for Puspesh's card), empty status files, the steward's thread and its daily run only. Depends: T4, T6, T9. Done when: e2e on a fixture type: init, new, a tightening (applies at once), a loosening (waits for approval), a half-applied change finished on the next wake.
- **T13 Schedules and basic steward** (M). templates/schedule-run.md: a fresh run looks up the role's thread in agents.json and wakes it. roles/steward.md with only the core checks: for factories whose type declares a code host, commits and merges on main against the ledger through the code host interface; each approval's cited source re-checked; records against templates; checkpoints over 4 KB; schedules not explained by an applied change; task changes by the label's lead (by adapter capability, else via status.json). index.py regenerates context/INDEX.md. Flags go to the orchestrator as requests; writes steward/<date>.md and latest.json; "run steward now" with the 30-minute guard. Depends: T3, T4, T9. Done when: each check has a fixture that trips it.
- **T14 Development factory type** (M). type.yaml (one area; lead, worker, reviewer with model different-from-worker; 3 workers + 1 reviewer; no auto actions; approval actions merge_code_pr, env_var_change; asks_per_day 5; triggers request and schedule, deploy declared but off without a relay; services code host and task store; plan home docs/plans/<slug>/ with merge as approval); roles extending T10 (plan PRs, PR watching for merge only, merge check, docs in the same PR, no pushes after review); registry.yaml referencing and tightening core entries; principle pack; templates/claude-checkpoint.md for the target repo's CLAUDE.md. Depends: T3, T6, T7, T8, T10. Done when: T6 validates it and a factory.yaml for "nightshift builds itself" (code repo = master repo) validates.

### Wave 4: assemble and check (2 in parallel)

- **T15 Integrate and end-to-end dry run** (L). SKILL.md (modes orchestrator, lead, worker, reviewer, steward, validator; which file to read when), VERSION 0.1.0, CHANGELOG, tools/package.py. tests/e2e: a scratch project runs init, new development (real type), scenario 1 (plan PR, 2 workers, 1 review round, merge) and the change path, checking every ledger event. Builds a release candidate zip, not the release. Depends: T11 to T14.
- **T16 Genericity check, part 2** (M, R2). Content and website factories as factory.yaml sketches against the final schemas, roles and registry; walk scenarios 2, 3, 6, 8, 22 and 30 on paper; list anything in the core that assumes code, a repo or GitHub outside an adapter or the development type. Done when: docs/genericity-check.md shows zero blocking gaps, or each gap has a fix task. Depends: T15's inputs (T1 to T14).

### Release and switch-on

- **P4.1 to P4.4 (Puspesh)** Merge each wave's PR from core-integration into main, at the end of each wave. They don't block the next wave.
- **T17 Release** (coordinator, S). After the last merge: tag v0.1.0 on main's merge commit and build nightshift-core-0.1.0.zip into project files (nightshift-releases/).
- **P5 (Puspesh)** Upload the zip in claude.ai Settings, Skills. A review card can save only SKILL.md, so a skill with scripts and role files needs the upload.
- **P6 (Puspesh)** Add the two project-instructions lines (read nightshift.yaml first; checkpoint pointer).
- **T18 Switch on** (coordinator). /factory init, then /factory new development with the master repo as its code repo; both stop at Puspesh's cards.
- **P7 (Puspesh)** Approve the init card (including principles.md moving in) and the new-factory card; merge the lead's setup PR (CLAUDE.md checkpoint section). T18 then finishes the apply checklist.
- **T19 First real run and first-trial tests** (development factory). Its first plan is stage-2 item S1, run hands-on end to end; alongside, compaction probes on a lead and the orchestrator, one lead replacement, worker-to-lead messaging, a named-model start. Done when: the run record and ledger match scenario 1, and each first-trial test has a result in research/tests/.

## Stage 2: built by the development factory in this project

Each item is a plan the factory's lead writes in docs/plans/<slug>/ (Puspesh merges the plan PR, then the code PR). Parallelism is the factory's limit: 3 workers + 1 reviewer at once.

| Wave | Item | Depends on | Puspesh step |
|---|---|---|---|
| 2A | S1 Announcements (send, acks, freeze) | core | merges |
| 2A | S2 Status generators: flow.json, releases.json, stage times | core | merges |
| 2A | S3 Temporary factories, /factory end and remove, shutdown checklist (doc-edit withdrawal added by S10) | core | merges |
| 2A | S4 Non-code plans approved on a card (project files, frozen v<N>/) | core | merges |
| 2B | S5 Daily report and weekly review | S2 | merges; report time |
| 2B | S6 Control page | S2 | merges; opens the page once ("Allow") |
| 2B | S7 Approval rules AR-n | S4 | merges; approves the first rule |
| 2B | S8 Beads task store adapter | test 5 | throwaway repo for test 5 |
| 2B | S9 Another model tool (second_opinion) | core | key as network secret, spending cap |
| 2C | S10 Learning every day (lessons, L-numbers, doc edits) | S5 | merges |
| 2C | S11 Steward in full (proposals, more cross-checks, auto proposals) | S5 | merges |
| 2C | S12 Content factory type | S4 | Notion or Drive for the calendar |
| 2C | S13 Relay and uptime adapter | core | chooses uptime service; deploys relay; webhooks |
| 2D | S14 Triage, incidents, alert path | S13, test 1 | API token test |
| 2D | S15 Host adapter (Vercel first), rollback, host readings in status.json | S13, tests 3 and 4 | host test project; Vercel plan |
| 2E | S16 Website factory type | S14, S15 | which sites are commercial |
| 2F | S17 Build acceptance test (throwaway website factory, scenarios 3, 5, 13, 26, 27, 28) | S10, S16 | test site |

Every stage-2 change to the core skill or a factory type is an approval action. A new skill version reaches the factory only when Puspesh uploads it; running threads keep the copy they started with.

## Agent plan

Stage 1 is run by the coordinator as orchestrator. Every builder is a fresh thread for one task, on the project default model (Opus). The two reviewers are standing threads on a different model (Fable, P9); each reviewer's first step is to confirm its model and record it. Each thread may use one level of subagents. Builders work on their own branch and open a PR into `core-integration`; after the reviewer passes (max 2 rounds, P8) the builder merges it there with a merge commit (an internal write to a non-default branch). The coordinator opens one PR per wave to main for Puspesh.

| Wave | Builders (one thread per task) | Reviewers | Threads at once |
|---|---|---|---|
| 0 | coordinator: T0 | none | 0 |
| 1 | T1, T2, T3 | R2: T1, T2, T3, then gate | 4 |
| 2 | T4, T5, T6, T7, T8, T9, T10 | R1: T4, T5, T6, T8 · R2: T7, T9, T10 | 9 |
| 3 | T11, T12, T13, T14 | R1: T11, T12, T13 code · R2: T11, T12, T13, T14 text | 6 |
| 4 | T15; T16 by R2 | R1: T15 · a fresh Opus thread reviews T16 | 3 to 4 |

Stage 1 total: 16 builder threads, 2 reviewer threads, 1 checker thread. Peak 9 at once in wave 2; if that is too many for the usage limit, cap at 6 and wave 2 takes two rounds.

Stage 2 (the development factory): 1 standing lead, up to 3 workers + 1 reviewer at once, the steward, and the coordinator as orchestrator; threads_max 6 with one slot kept for incidents. Puspesh merges every plan and code PR and uploads each new skill version.

## Untested, with fallbacks (none blocks the core)

| Item | Core use | Fallback |
|---|---|---|
| Orchestrator posts decision cards | approvals | typed "approve R-88 4f2c" |
| Orchestrator reminders | deadlines, 2-minute take | deadlines checked at each wake and by the steward |
| Script bundled in a skill runs on the coordinator | ns.py | validator thread computes hashes and writes generated files |
| Thread starts on a named model | reviewer on another model | thread switches its own model first, or review in a subagent with its model set |
| Worker messages its lead directly | requests | worker messages the orchestrator, naming its lead |
| PR watching from a thread | merge as approval | lead checks PR state when its reminder fires (public-repo path) |
| bd dolt push from a thread | not in core | task files adapter |
| Real API-started session (test 1), host tests 3 and 4 | not in core | stage 2 only |

## Spec points this plan raises (for the redesign thread; the spec isn't edited here)

1. A review card saves only SKILL.md, so the core skill (scripts, role files, templates) is saved by uploading a zip (P5). The spec says "saved by review card".
2. The spec's core list leaves out three things the core needs: the generic effect steps behind "act" (T5), POLICY.md rendering (T12) and context/INDEX.md (T13). This plan includes them.
3. Init in the core creates only the steward's daily run; the daily report, weekly review and control page come with S5 and S6.
