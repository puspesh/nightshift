"""Test double for a task store with no actor history: reads tasks.json beside the project root."""
import json
from pathlib import Path


def cli(argv, ctx):
    p = Path(ctx.root).parent / "tasks.json"
    tasks = json.loads(p.read_text()) if p.is_file() else []
    if argv[0] == "list":
        f = argv[argv.index("--factory") + 1]
        return {"tasks": [t for t in tasks if t["factory"] == f]}
    return {"task": {}, "history": []}
