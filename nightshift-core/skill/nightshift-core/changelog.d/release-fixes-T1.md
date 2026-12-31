### The release keeps the Unreleased heading (plan release-fixes v1)

- `package.py --release` leaves an empty "## Unreleased" heading above the new version, so a task of a plan approved before core-follow-ups-5 still has a place to write its entry. The entries under the heading and every changelog.d file go under the new version once each; a run that stopped before removing the files is finished by the next one, with nothing lost or repeated; a release with no entries is still refused.
