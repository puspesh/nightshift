# nightshift-core

Nightshift as a skill for Claude Projects: one core skill that a project's coordinator runs as the orchestrator, plus factory types (development first) that a project sets up with `/factory`. Each factory has its own goals, agents, rules and task list, and every outside effect (a merge, a deploy, a post) is checked and logged.

This folder is being built on the `nightshift-core` branch. Nothing here changes the rest of the repo. The build plan is [docs/plans/core/work-plan.md](docs/plans/core/work-plan.md).

## Layout

| Path | What it holds |
|---|---|
| `skill/nightshift-core/` | The core skill: SKILL.md, role files, templates, and `scripts/ns.py` with its library `scripts/nslib/` |
| `adapters/<role>/<name>/` | One adapter per outside service, behind a role interface (task store, code host, ...) |
| `types/<type>/` | Factory types, such as `development` |
| `registry/` | The effect registry: one file per effect type |
| `schemas/` | JSON schemas for records, config and adapters |
| `docs/` | The contracts: [cli.md](docs/cli.md), [plan-tasks.md](docs/plan-tasks.md), formats, config, adapters |
| `tools/package.py` | Builds the skill zip for upload (`python3 tools/package.py`), and checks one (`--check`) |
| `tests/` | pytest suites, one folder per part; `tests/e2e/` runs the unpacked zip end to end |

## Running the tests

Python 3.10 or later; the skill itself uses only the standard library. Tests use pytest.

```
cd nightshift-core
python3 -m pytest -q
```

Builders: read [CLAUDE.md](CLAUDE.md) first.
