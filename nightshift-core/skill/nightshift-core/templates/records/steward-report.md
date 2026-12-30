---
# Template: steward report. Fields: schemas/records/steward-report.json. Rules: roles/steward.md.
# Written by: ns.py steward run (also steward/latest.json with the same fields). Writer: the steward.
id: null  # required; stamped by ns.py
skill: null  # required; stamped by ns.py
written_at: null  # required; stamped by ns.py
role: null  # stamped by ns.py from --role
run: null
run_at: null  # required
checks: []  # required; each {check, result, detail}
flags: []  # required; each {check, what, factory, request}
proposals: []  # required; always [] in the core
counts_per_action: {}  # required; verified runs in a row per action name
---

## Flags

<!-- One line per flag, with the request id it was raised as. -->
