---
# Template: run record. Fields: schemas/records/run-record.json. Rules: actions.md, "report".
# Write with: ns.py record write run-record --factory NAME --from FILE. Writer: the run's lead. Lists only grow.
id: null  # required; stamped by ns.py: the run id
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # stamped by ns.py from --role
run: null
factory: null  # required
area: null
lead_number: null
policy_hash: null  # required; the factory's effective rules at the start of the run
trigger: null  # required; {kind: ..., at: ...} plus intake, request, schedule or note
plan: null  # plan slug and version
timeline: []  # required; each {at: ..., note: ...} plus stage and task when a task moves
decisions: []  # required; decision ids in decisions.md, or one-line decisions
ledger_events: []  # required; ledger event ids this run wrote or relied on
lessons: []  # required
other_model_calls: []  # each {at, tool, adapter, sent, result, effect}, appended by ns.py ask-model
probe_answers: []  # each {question, answer}, at a lead replacement
result: null  # required; null while open, then done | failed | expired | ...
result_note: null
goal_readings: []  # each {goal, value, target, measured_at, source}, and reason and fix when off track
reverted: []  # each {run, by}: an earlier run of this lead whose merges a rollback took off, and the rollback's done event
---

## Summary

<!-- Optional: what happened, in a few lines. The fields above are the record; this is for people. -->
