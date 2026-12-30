"""Test double for the code host interface: reads code-host.json beside the project root."""
import json
from pathlib import Path

from nslib import NotFound, OutsideFailure


def _data(ctx):
    p = Path(ctx.root).parent / "code-host.json"
    return json.loads(p.read_text()) if p.is_file() else {}


def cli(argv, ctx):
    data = _data(ctx)
    calls = Path(ctx.root).parent / "code-host-calls.json"
    calls.write_text(json.dumps((json.loads(calls.read_text()) if calls.is_file() else []) + [argv]))
    repo = argv[argv.index("--repo") + 1]
    if data.get("down"):
        raise OutsideFailure("down: the code host didn't answer")
    if argv[0] == "commit-log":
        return {"commits": data.get("commits", {}).get(repo, []), "truncated": data.get("truncated", False)}
    if argv[0] == "list-branches":
        return {"branches": data.get("branches", {}).get(repo, []), "truncated": False}
    if argv[0] == "list-drafts":
        return {"drafts": data.get("drafts", {}).get(repo, []), "truncated": False}
    if argv[0] == "pr-state":
        pr = argv[argv.index("--pr") + 1]
        st = data.get("prs", {}).get(repo, {}).get(pr)
        if st is None:
            raise NotFound(f"no PR {pr} in {repo}")
        return st
    raise NotFound(argv[0])
