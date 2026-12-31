# Decisions: incidents

## D1: the triage line is made and parsed by the script

- size: minor
- status: settled
- options: the triage agent writes its line freely and the orchestrator reads it; `ns.py triage line` makes it and `ns.py triage take` parses it
- choice: the script makes and parses the line
- why: the line crosses from an untrusted path (a session started from outside) to the orchestrator. A fixed format that the script writes and checks keeps free text out (P11) and is the same in every factory, so it stays generic.
- decided_by: dev-lead
- decided_at: 2026-12-31T03:57:38Z
- supersedes: none
- source: none
