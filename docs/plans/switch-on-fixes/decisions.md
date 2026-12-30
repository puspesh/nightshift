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

## D2: May a plain reply approve when only one approval is open?

- size: major
- status: debating
- options: no, a reply must name the number (replies.md today); yes, when exactly one approval is open and the reply names none
- choice:
- why: an approval rule is a product decision (P5), and the second option loosens it (P3). The orchestrator is asking the owner. T7 waits for this.
- decided_by: owner
- decided_at:
- supersedes: none
- source: reviews/drift-check-2026-12-30.md, finding B1

## D3: A plain reply counts when exactly one approval is open

- size: major
- status: settled
- options: as in D2
- choice: yes. When exactly one approval is open and the owner's meaning is clear, a reply without a number counts; the orchestrator records it for that request's exact hash and says what it recorded. In every other case it asks.
- why: the owner's decision.
- decided_by: owner
- decided_at: 2026-12-30T14:03:47Z
- supersedes: D2
- source: card answer recorded in the project's context/answers.md, "Plain replies as approvals"
