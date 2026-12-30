---
# Template: change. Fields: schemas/records/change.json. Rules: commands/factory.md (the change path).
# Write with: ns.py change propose --from FILE. Only steps[].done_at, status, validator and approval are filled in later, by ns.py.
id: null  # required; stamped by ns.py
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # stamped by ns.py from --role
run: null
short: null  # required; about 28 characters, at most 40
factory: null  # required; factory name, or null for a project-level change
command: null  # required; the command text as typed
requested_by: null  # role that asked for the change
diff: null  # required; the effective rules before and after
class: null  # required; tighten | loosen
class_rule: null  # required; the fixed-list item that decided it, or unlisted (= loosen)
hash: null  # required
validator: null  # required once approved; {passed: ..., run: ..., output: ...}
status: null  # required; proposed | approved | applying | active | rolled-back | rejected | expired
steps: []  # required; each {step: ..., done_at: null}, each safe to repeat
schedules_on: null  # set by ns.py change propose from the change's files, in the hash: the steward schedule keys (steward, daily_report, weekly_review) this change switches on
approval: null  # required once an approved loosening: the approval event id
end: null  # for /factory <name> end: the end block (docs/formats.md, "Ending a factory")
remove: null  # for /factory remove: the remove block (docs/formats.md, "Ending a factory")
---

## Proposed files

<!-- The new factory.yaml or other files, in full, as they will be applied. -->
