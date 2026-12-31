# Change entries

One file per change entry, so two open PRs never conflict over CHANGELOG.md.

- **Who writes one.** A task of a plan approved after the plan core-follow-ups-5 writes its entry here, as `<plan>-<task>.md`, such as `daily-report-2-T3.md`. Where that plan's checks ask for one CHANGELOG entry under Unreleased, they mean one file here. Tasks of plans approved before core-follow-ups-5 keep writing under "## Unreleased" in CHANGELOG.md until they are done. core-follow-ups-5's own entry is a file here.
- **What it holds.** A `### ` heading that names the change and its plan, then the entry's lines, exactly as they should read in CHANGELOG.md. No `#` or `##` heading.
- **The release.** In the release PR, set VERSION to the new version, then run `python3 nightshift-core/tools/package.py --release`. It puts the entries already under "## Unreleased", then every file here by plan and task number, under the new version in CHANGELOG.md, and removes the files. An empty "## Unreleased" heading stays above the new version, for the tasks of plans approved before core-follow-ups-5. This README stays. Commit the result before building the package, which leaves this folder out.
