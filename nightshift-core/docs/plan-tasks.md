# The work-plan task table

Every plan's `work-plan.md` holds one task table. The task store adapter reads it with `ns.py tasks from-plan` and creates one task per row, so tasks are never typed in by hand, and status lives only in the task store, never in the plan (spec, "The plan format"). This file is the table's format. It is the same for every factory: a code task and a content task differ only in what they touch and check.

## Where it goes

Under a heading `## Tasks` in `work-plan.md`, as one markdown table with these columns in this order. The header row must match exactly; other tables in the file are ignored.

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
| `kind` | yes | one of `build`, `review`, `research`, `doc`, `setup`, `check` | What sort of work, so the lead picks the role. A factory type may add kinds in its own type file; it can't remove these |
| `touches` | no | paths or globs, separated by `; ` | What the task may write. Two tasks that run at once must not touch the same path. Empty means it writes nothing outside its own reports |
| `depends` | no | entries separated by `; ` | What must be done first. An entry is a task id in this plan (`T1`), a provided name from another factory (`<factory>:<name>`, which must exist in that factory's `provides`), or `decision:<id>` for an open decision in decisions.md |
| `checks` | yes | checks separated by `; ` | The acceptance checks. Frozen with the plan version (P7): changing one means a new plan version that Puspesh approves |
| `size` | yes | `S`, `M` or `L` | S is one sitting, M one thread, L one thread with subagents |

A cell can't hold a pipe; write "or" instead. Leading and trailing spaces are trimmed.

## Task ids in the task store

The task store id is `<slug>/v<N>/<id>`, for example `pricing-page/v2/T3`, where `<slug>` is the plan's folder name and `<N>` its version. Reading the same version again changes nothing (`unchanged`).

- Split: when a task turns out bigger than planned, the lead writes a new plan version in which row `T3` is replaced by rows `T3.1`, `T3.2`. The plan itself carries no status, so the split is recorded only by the new version and the task store.
- New version: `tasks from-plan` for `v<N+1>` creates every row of the new table as `<slug>/v<N+1>/<id>`, and marks each open `v<N>` task as `superseded by v<N+1>`. A row whose cells are all unchanged from `v<N>` keeps its history through a `continues: <slug>/v<N>/<id>` link. Done tasks are never changed.

## What `tasks from-plan` refuses

Exit 1 with the list, and creates nothing, if any row: misses a required cell, repeats an id, names an unknown kind or size, depends on an id not in the table, or forms a dependency loop; or if two rows with no dependency path between them touch the same path.
