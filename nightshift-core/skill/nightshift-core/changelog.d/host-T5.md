### The host role: readings, rollback and the freeze after it (plan host v1)

- The relay serves the host routes: `status`, `deploys` and `logs` read the host, and `rollback` and `promote` change it. A change needs its route's token and the effect's key. The relay refuses a repeat, a test alert's key, a closed incident's key, a second change while one is running, and a rollback past the host's `rollback_depth`. If the relay stops partway through a change, the next request for that target settles it from the host's own list and never runs it twice. Agents never hold the host's key.
- A final production deploy event reaches triage as an alert that is never urgent.
- Two new effects: `rollback_previous`, which a factory may list as auto, and `promote`, which always waits for the owner. A host adapter is reached through the relay, so its folder may hold only its manifest, and these effects then run without adapter hooks. An adapter of any other role with no code still stops the effect.
- `ns.py host precheck` says whether an auto rollback may run, and gives the reason when it may not. It reads what the newest deploy holds from the code host, and says yes only for one recorded merge of this factory whose plan has two or more tasks and says it is safe to roll back. A test alert runs the pre-check and never rolls back.
- The rollback window is now a setting of the effect, `effect_settings.rollback_previous.rollback_window`. `incident.rollback_window` is still read, the shorter of the two wins, and a factory can only shorten its type's window.
- When the host holds deploys after a rollback, merges and deploys of every factory on that target are refused as `frozen` from the rollback's done event until a promote is done. The rollback itself is never held. roles/lead.md lists the lead's steps after a rollback, and each lead marks its own rolled-back runs `reverted`.
- `ns.py host status`, `deploys` and `logs` give leads and reviewers the host's readings, and a lead can put the live deploy and its check in `status.json`. The steward's new `deploys` check flags a deploy, rollback or promote that the ledger doesn't explain.
- The only host adapter so far is `adapters/host/fake/`, for tests. It does nothing outside, so no factory can roll back a real site yet.
- A real host adapter still needs three things: rollback through the host's API on the owner's plan; a repeated change key treated as the same change, or `rollback` left out of its operations; and a way to say which repo each target deploys from, since the pre-check answers no for a factory with more than one repo.
- Known limits, for a later plan:
  - The freeze is per factory, not per repo: it also holds merges to a repo that doesn't deploy to the target.
  - Targets are matched by name across factories, so two different sites with one name would freeze each other.
  - A `reverted` mark doesn't check that the rollback held that run's merge.
  - The steward's `deploys` check treats any deploy that a rollback or promote once named as explained.
