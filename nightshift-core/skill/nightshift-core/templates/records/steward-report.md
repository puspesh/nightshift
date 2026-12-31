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
proposals: []  # required; work proposals filed this run: what, factory, intake, source, trust
counts_per_action: {}  # required; verified runs in a row, keyed <factory>:<action>
auto_proposals: []  # optional; auto proposals written this run: factory, action, runs, since, request
to_confirm: []  # optional; approval events left to confirm: event, source, path, and option when recorded
confirmed: []  # optional; approval event ids confirmed by reading their source
confirmed_on_record: []  # optional; card-sourced event ids passed on their recorded option (the tap is the orchestrator's word)
---

## Flags

<!-- One line per flag, with the request id it was raised as. -->
