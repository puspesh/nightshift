# Decisions: switch-on-fixes

## D1: Ignored plan files are force-added, not un-ignored

- size: minor
- status: settled
- options: `git add -f` and say so in the PR; let the setup PR add exceptions to the repo's `.gitignore`
- choice: `git add -f`, checked first with `git check-ignore`
- why: it needs no change to the factory's scope, and once a file is tracked the ignore no longer touches it. Changing `.gitignore` would widen the scope, which only the owner can do through /factory.
- decided_by: dev-lead
- decided_at: 2026-12-30T13:10:00Z
- supersedes: none
- source: none
