---
# Template: checkpoint. Fields: schemas/records/checkpoint.json. Method: checkpoint.md.
# Write with: ns.py record write checkpoint --lead-number N --from FILE (rewritten in place). Under 4 KB. Pointers by id only; no copies, no credentials.
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # required; the role held
run: null
agent: null  # required; the thread id holding the role now
lead_number: null  # required
last_event: null  # required; the last ledger event this agent saw
# required; the decision it faces when it resumes
opening:
  goal: null
  scope: null
  done_when: null
  verify_first: []
  waiting_on: []
  corrections: []
pointers: []  # required; ids of plans, requests, runs, decisions, events in play
unresolved: []  # required; what no file holds yet. Never a guess
---
