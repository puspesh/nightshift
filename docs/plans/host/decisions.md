# Decisions: host

## D1: test the host flow against a fake host adapter

- size: minor
- status: settled
- options: wait for a real host adapter; build the general flow against a fake host with every capability as a switch
- choice: a fake host adapter in adapters/host/fake/
- why: the platform and host are open (R-14), and the host test hasn't run. A fake host lets the whole flow be built and tested now, generic across hosts, and a real adapter later is a new folder that reruns the same end-to-end test.
- decided_by: dev-lead
- decided_at: 2026-12-31T03:57:38Z
- supersedes: none
- source: none
