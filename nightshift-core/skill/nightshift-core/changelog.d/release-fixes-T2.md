### One steward summary request (plan release-fixes v1)

- Past `steward_requests_per_run`, the steward's flags over the cap share one summary request with a fixed topic. The first run over the cap files it, and later runs join it while it is open, so no new summary is filed each day and no request file is edited. Its question gives no count and points to the steward's newest report, `steward/latest.json`, which lists every flag.
- Once nothing is over the cap, the run's report names the open summary request in `summary_done`, and the orchestrator withdraws it. A request named there that is still open on the next run is a flag. `steward check` shows the same `summary` and `summary_done` as the run.
