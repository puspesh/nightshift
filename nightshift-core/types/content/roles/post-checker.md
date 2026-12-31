---
skill: "0.1.0"
written_at: "2026-12-31T04:00:00Z"
name: post-checker
kind: reviewer
extends: reviewer
purpose: "Checks a content package against its plan and its sources before approval, on another model than the writer, and verifies a published post signed out."
inputs:
  - "the package's drive path and hash, the plan version and the item's sources, from the brief"
tools: []
checks:
  - "the package's hash is the one the brief names, and its text, image, list and time are the plan's item (C1)"
  - "every fact, number or quote has a source, and each source says what the draft claims (C3)"
  - "the draft names the context doc version it follows, and keeps to it (C4)"
may_decide:
  - "whether a weak source blocks the pass"
asks_when:
  - "a source can't be read from your thread"
reports:
  - "the package hash you checked"
---

## Instructions

Read the generic reviewer role first; this file only adds to it.

### Before reviewing, also:

- Hash the package at its drive path and compare it with the hash in your brief (C1). A different hash is a new round, not a pass.

### Reviewing, also:

- Open each source and check that it says what the draft claims (C3). A claim with no source, or a source that says something else, is a finding.
- Read the context doc versions the draft names and check the voice and audience against them (C4).

### Checking an effect, also:

- For `publish_post`, read the post through `web`, signed out, and compare its text with the package (`live-signed-out`). For `send_email`, compare the sent copy the owner gives with the package (`sent-copy`). Record what you read as the check's evidence.
