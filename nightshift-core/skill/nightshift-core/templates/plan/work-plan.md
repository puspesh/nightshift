---
# Template: a plan's work-plan.md: who does what, in which order. Rules: roles/lead.md, "Writing a plan".
# The task table's format is docs/plan-tasks.md; `ns.py tasks from-plan` reads it. No status here.
plan: null  # required; same as design.md
version: null  # required; same as design.md
---

## Tasks

| id | title | kind | touches | depends | checks | size |
|---|---|---|---|---|---|---|

## Graph

<!-- Waves from the Tasks table: tasks that touch different things run in parallel, tasks that touch the
same thing form a chain, S-size tasks go to subagents, parallel waves end in one integration step that is
reviewed as a whole. `ns.py plan graph` writes this in stage 2; until then the lead writes it from the table
by these rules and changes nothing else. -->

## Envelope

<!-- What this plan uses, within the factory's effective envelope: threads at once, threads in total,
review rounds, deadline (working time, not time waiting on the owner). threads_in_total is this plan's
own count; it counts against the factory's threads_per_day, together with every other run that day.
threads_at_once and review_rounds may not exceed the envelope's values. -->

| threads_at_once | threads_in_total | review_rounds | deadline |
|---|---|---|---|
| | | | |
