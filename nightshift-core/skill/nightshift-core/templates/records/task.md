---
# Template: task file (task files adapter only). Fields: schemas/records/task.json; ids: docs/plan-tasks.md.
# Write with: ns.py tasks create / tasks update. Writer: the label's lead, with its lead number.
id: null  # required; <slug>/v<N>/T<n>; file name uses __ for /
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # stamped by ns.py from --role
run: null
title: null  # required
factory: null  # required
plan_task: null  # required; the plan's task id
stage: null  # required; ready | build | review | waiting | done
stage_since: null  # required
blocked: false  # required
depends: []  # required; task ids
waits_on: []  # required; task, request or decision ids
owner: null  # required; the role doing it
done_when: null  # required
links: []  # each {factory, task, relation}; cross-factory links
updated_by: null
lead_number: null
closed_reason: null  # when done: done, or superseded by v<N>
---

## Notes

<!-- Optional. -->
