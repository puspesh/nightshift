---
# Template: factory status (status.json, or status-<area>.json with several areas). Fields: schemas/records/status.json.
# The file itself is JSON with these fields; this template lists them in record form. Writer: that area's lead.
# The orchestrator's status files (status/waiting.json, agents.json, schedules.json, tools.json) have no template: ns.py writes them.
skill: null  # required
written_at: null  # required
role: null  # the lead's role
run: null
factory: null  # required
area: null
lead_number: null  # required
state: null  # required; running | idle | paused | blocked | incident | setup | ended
reason: null  # required; one line
current_task: null  # required; task id or null
taken: []  # required; each {intake, decision, at, reason}
plans: []  # required; each {slug, version, status}
tasks: []  # required; each {id, stage, stage_since, blocked, waits_on}
last_runs: []  # required; each {run, result, at}
goals: []  # required; each {goal, value, target, pace_needed, measured_at, source}
pending_checks: []  # required; each {effect_id, next_check_at}
open_requests: []  # required; request ids
readings: []  # at most 24, newest first
agents: []  # each {role, state, now, last_seen}
---
