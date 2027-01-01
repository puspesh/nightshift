---
plan: core-follow-ups-6
version: 1
factory: nightshift-dev
area: core
lead: dev-lead
---

# Core follow-ups 6: small fixes held from reviews

## Goal and why

Serves G1. Reviewers of the relay, incidents, learning, core-follow-ups-5, second task store and hosting plans found small gaps outside each task's frozen scope. They were held for a follow-up plan rather than built without approval. None blocks the next release; the two that would are in the plan release-fixes (approved). Item 21 must land before any factory switches to the second task store.

## Scope

Each item names the review that found it. A task first confirms the item is still open on the base branch, and drops it with evidence if a later merge fixed it.

### Relay and incidents

1. **A fire recorded as sent before the call** (PR 214). The relay core records a fire as `sent` before the platform call returns, so a stop between the two leaves `sent` for a fire that never went out. Record it as `pending` first and set `sent` or `failed` from the call's result; a pending fire found on the next run is retried once, by its event id.
2. **A waiting outage holds its place** (PR 214 round 2). A key still waiting with no further repeats keeps its free place until it closes, and blocks others. A waiting key gives up its place after its first refused or failed fire's window ends, and gets it back on its next repeat.
3. **Incident open order** (PR 218). `incident open` writes the incident file before it marks the item taken, so a stop between the two leaves a file with no taker and a retry is refused. Mark it taken first, and let a retry finish a half-done open.
4. **Triage's running count** (PR 219). `running`, written by nslib/status.py's intake counts, counts undecided items, queued ones included. Rename it to `undecided`, keep `running` readable for one version, and say what it counts in docs/cli.md.
5. **Repeats after a take** (PR 219). roles/orchestrator.md doesn't say that later repeats of an item a lead took go to that lead. Say it, as the code already does.

### Learning

6. **Lessons from a repo-held plan** (PR 187, note 1). A decision whose origin is a plan held in the repo is never found, so its lesson is always dropped. Look the plan up on the base branch with the plan reader in nslib/plans.py.
7. **A lesson with no doc** (PR 187, note 2) is dropped again on every run. Drop it once and record why.
8. **A rule never sighted** (PR 187, note 3) is never retired. Retire it after the same window as a rule that stopped being sighted.
9. **Conflict flags** (PR 187, note 4) don't reach the steward report's flags. lessons.py returns them (T2) and the steward report lists them (T3).
10. **Older accepted doc edits** (PR 221). An edit accepted before the accept carried `doc` and `place` is refused by `lessons apply` with no way forward but a new edit. Mark such an edit `redraft`, so the steward drafts it again.
11. **`lessons apply` order and its writer line** (PR 216). Apply writes the doc before its ledger event. Write the event first and let a retry finish, as `rule revoke` now does. docs/formats.md says the edit file is "written by the steward only", while answer, apply and end set fields on it: name each writer.

### Steward and approvals

12. **Card-cited approvals after taps are recorded** (PR 224, PR 227). A new approval that cites a card instead of the tap is not refused or flagged. The steward flags an approval citing a card when it was written by a skill version that records taps (its skill stamp), and roles/orchestrator.md says to cite the tap.
13. **Work proposals on a factory whose base branch isn't the default** (PR 225). The code host's search covers only the default branch, so proposals are off there. When the code host adapter can't search the base branch, the TODO search reads the base branch's tree through the adapter's file listing, and only within the factory's `scope`.
14. **The setting's name in the plan text** (PR 227). core-follow-ups-5's frozen design names `steward.requests_per_run`; the setting is `steward_requests_per_run`. The frozen copy stays as it is. docs/config.md already names it right; the change entry for this plan says which name is right.

15. **Hashing on every read of the second task store** (PR 223). Every read hashes the whole saved copy. A reader keeps the hash of the generation it last checked, by its manifest, and checks again only when the generation changes. A bad manifest still counts as not there yet.

17. **A code host named inside the task store** (PR 230). The second task store's adapter checks the commit author's email against one code host's noreply domain by name. It takes the domain from the code host adapter's manifest instead.
18. **Unpushed copies** (PR 230). With a repo home, a failed push leaves `pushed: false` and nothing retries or reports it. The steward counts unpushed generations beside unconfirmed ones, and the next write retries the push.

19. **A repo home for a repo listed as `owner/name`** (PR 230). The store refuses it today, since it builds no code host address. The code host manifest schema gains an optional `git_url` pattern with an `{address}` placeholder, the code host adapter's manifest sets it, and the store reads it through the adapters layer. With no pattern the refusal stays.

20. **Closing tasks after a lead has ended** (PR 231). On the second task store the orchestrator closes a factory's tasks by raising a live lead entry, so a factory whose lead already ended can't have them closed. The orchestrator may raise from the ended lead's last number, recorded in agents.json (`agents raise-lead`), as long as no lead of that area is live.

21. **`tasks migrate` lists twice** (PR 231). It decides what the store holds from one listing before its start, so a migrate run by mistake against a store in use could add copies on top. It lists again after the start and refuses if anything changed. Must land before any factory is switched to the second task store.

22. **The rollback pre-check reads the whole commit log** (PR 234). It passes the previous deploy's time as `since`, so it reads only that range.

23. **Hosting targets matched by name across factories** (PR 235). Two different sites with the same target name in two factories would freeze each other. The freeze and the reverted marks match a target by its address on the host, not its name.

### Tests

16. **The suite's run time** (PR 230). The whole suite takes about 16 minutes, close to a worker's 15-minute command limit, mostly in the second task store's tests, which wait in real time. Those waits take the clock the store is given, as other commands take `--now`, so tests pass a test clock instead of sleeping. A few tests keep real time, marked so. No test is skipped or removed. Target: the whole suite under the worker's command limit, aiming at 5 minutes.

## Out of scope

- An outside calendar shared by two factories: a later calendar adapter plan.
- The two fixes needed before the next release: plan release-fixes.

## Effects

None outside. Each task is `merge_code_pr` on the auto rule once the plan is approved (R-10).

## Acceptance checks

Frozen for version 1 (P7).

1. Items 1 to 5: each has a test (relay items under `node --test`, failing rather than skipping without node), or a doc test for item 5.
2. Items 6 to 11: each has a test; a retry after a stop between apply's event and its doc write finishes it, and a changed doc is refused.
3. Items 9 (the report side), 12, 13, 15, 22 and 23: each has a test, both settings of the adapter's search capability included; a changed or damaged generation is still caught.
4. Items 17 to 21 have tests, with a made-up code host manifest. Item 20 is refused while any lead of that area is live, a lead started afterwards takes a higher number, and nothing a lead saved is changed. Item 16: the whole suite runs within the worker's command limit (target 5 minutes), with the same number of tests as before, and the tests that keep real time say why.
5. Whole suite passes on the merged base branch (`python3 -m pytest -q` in nightshift-core/); one change entry file per task in changelog.d/; no vendor name; secrets scan clean; each item met or dropped with evidence.

## Risks and rollback

safe to roll back: yes. Each task is a revert PR.

- Renaming `running` could break a reader. Both names are read for one version.
- Reading a branch's tree for TODOs costs more calls than a search. It runs only when the search can't cover the branch, at most once a day, and within `scope`.

## Principles that apply

P1, P3, P5, P6, P7, P8, P9, P11, P12; D1 to D7. No exceptions.

## Open decisions

None for the owner.
