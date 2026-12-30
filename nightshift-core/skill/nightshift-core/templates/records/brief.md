---
# Template: brief, the opening message to an agent. Fields: schemas/records/brief.json. Not stored as a file.
# Check with: ns.py record check-brief --from FILE. Writer: the lead, or the orchestrator for a new lead.
id: null  # optional; a brief has no file
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # required; the writer
run: null
agent_role: null  # required; the role it starts
kind: null  # required; the agent's role kind
factory: null  # required if kind is lead
lead_number: null  # required if kind is lead
task: null  # required unless kind is lead
plan: null  # required unless kind is lead
done_when: null  # required unless kind is lead
touches: []  # required unless kind is lead
deadline: null  # required unless kind is lead
tools: []  # required
principles: []  # required; principle ids in force, e.g. P3
announcements: []  # required; ids of the active announcements for this agent, from `announce list --for ROLE` (actions.md, "announce")
report_to: null  # required; the role it reports to
model: null
---

## Task

<!-- What to do, in plain words. Cite plan, decision and principle ids; don't copy them. -->
