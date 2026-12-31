# The work-plan task table

Every plan's `work-plan.md` holds one task table. The task store adapter reads it with `ns.py tasks from-plan` and creates one task per row, so tasks are never typed in by hand, and status lives only in the task store, never in the plan (spec, "The plan format"). This file is the table's format. It is the same for every factory: a code task and a content task differ only in what they touch and check.

## Where it goes

Under a heading `## Tasks` in `work-plan.md`, as one markdown table with these columns in this order. The header row must match exactly; other tables in the file are ignored. The core and every task store read it with one reader, `nslib.plans.read_task_table`, so the card plan approval gate and `tasks from-plan` always see the same table.

```markdown
## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|
| T1 | Add the pricing page | build | site/pricing/** | | page renders signed out; price matches price list | M |
| T2 | Review the pricing page | review | | T1 | reviewer on another model passes | S |
| T3 | Write the launch post | build | posts/launch.md | T1; website:pricing-live | post links the live page | S |
```

## Columns

| Column | Required | Format | Meaning |
|---|---|---|---|
| `id` | yes | `T<n>`, or `T<n>.<m>` for a split | Unique in this plan version. Never reused, even after a task is dropped |
| `title` | yes | one line, under 80 characters | What is done, verb first |
| `kind` | yes | one of `build`, `review`, `research`, `doc`, `setup`, `check`, or a kind in the factory type's `task_kinds` | What sort of work, so the lead picks the role. A factory type may add kinds with `task_kinds` in type.yaml (docs/config.md); it can't remove these |
| `touches` | no | `<place>:<path>` or a bare path (globs allowed), separated by `; ` | What the task may write, inside the lead's area scope. `<place>` is a place in that scope (a repo or a tool); it may be left out only when the scope has one place. Two tasks that run at once must not touch the same path in the same place. Empty means it writes nothing outside its own reports |
| `depends` | no | entries separated by `; ` | What must be done first. An entry is a task id in this plan (`T1`), a provided name from another factory (`<factory>:<name>`, which must exist in that factory's `provides`), or `decision:<id>` for an open decision in decisions.md |
| `checks` | yes | checks separated by `; ` | The acceptance checks. Frozen with the plan version (P7): changing one means a new plan version that the owner approves |
| `size` | yes | `S`, `M` or `L` | S is one sitting, M one thread, L one thread with subagents |

A cell can't hold a pipe; write "or" instead. Leading and trailing spaces are trimmed.

## Task ids in the task store

The task store id is `<slug>/v<N>/<id>`, for example `pricing-page/v2/T3`, where `<slug>` is the plan's folder name and `<N>` its version. Reading the same version again changes nothing (`unchanged`).

- Split: during a run the lead may split a task inside the plan's envelope, such as `T3` into `T3.1` and `T3.2`. It logs a decision in decisions.md and creates the new tasks with `tasks create`, citing that decision; no new plan version is needed. When the run closes, the steward checks that the task store matches the plan plus the logged splits.
- New version: changing the scope, the acceptance checks or the envelope makes a new plan version, which needs approval again. Once it is approved (roles/lead.md), `tasks from-plan` for `v<N+1>` compares the two tables by row id: a row that is new is created; a row whose `touches` or `checks` changed is paused (its open `v<N>` task continues as the `v<N+1>` task, same stage and history, with the blocked flag on, waiting on `plan:<slug>/v<N+1>` until the lead has checked the work so far against the new row and unblocks it); a row that is unchanged keeps running and is carried over to `v<N+1>` with its history; a row that was removed is closed as `superseded by v<N+1>`. A `v<N>` task that continues closes as `carried to v<N+1>`. Splits follow their parent row. Done tasks are never changed: a carried done task gets a done `v<N+1>` copy, and a done task whose row changed gets a fresh `v<N+1>` task.
- Closed is not finished: a closed task is in stage `done`, and only `closed_reason: done` means its work was finished. Count finished tasks by `closed_reason`.

## What `tasks from-plan` refuses

Exit 1 with the list, and creates nothing, if any row: misses a required cell, repeats an id, names an unknown kind or size, depends on an id not in the table, or forms a dependency loop; or if two rows with no dependency path between them touch the same path in the same place. Once the factory has a config it also refuses a touch outside the lead's area scope (or one with no place when the scope has several), and a `depends` of `<factory>:<name>` that the other factory doesn't provide.
