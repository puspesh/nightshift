"""nslib: the library behind ns.py, the nightshift core skill's one script.

Python standard library only, so it runs wherever the skill is copied
(cloud threads, the coordinator) with nothing to install.

Modules and their owners in the core build (docs/plans/core/work-plan.md):
- __init__.py (errors and exit codes), ids.py, hashing.py: T1
- records.py, ledger.py, numbers.py, status.py: T4
- effects.py: T5
- effective.py, validate.py, classify.py, secrets.py: T6
- apply.py, policy.py, setup_todos.py: T12
- steward.py, index.py: T13

The command-line contract for all of them is docs/cli.md. The errors
below are the only way a module reports failure to ns.py: ns.py turns
the class into the exit code and the JSON error, so every module and
every adapter fails the same way.
"""


class NsError(Exception):
    """Base error. ``code`` is the exit code, ``name`` the JSON error code."""

    code = 10
    name = "internal"


class CheckFailed(NsError):
    """The command ran, and the answer is no: validation findings, a failed check."""

    code = 1
    name = "check_failed"


class UsageError(NsError):
    """Bad arguments, an unknown command, a malformed id or field."""

    code = 2
    name = "usage"


class Refused(NsError):
    """Not allowed: would overwrite, wrong writer, stale lead number, missing or void approval."""

    code = 3
    name = "refused"


class NotFound(NsError):
    """An id, number, file or record that doesn't exist."""

    code = 4
    name = "not_found"


class NeedsPuspesh(NsError):
    """Only Puspesh can settle it: an unapproved config hash, an effect that can't be recovered."""

    code = 5
    name = "needs_puspesh"


class OutsideFailure(NsError):
    """An adapter's outside call failed (network, rate limit, service error). Safe to retry."""

    code = 6
    name = "outside_failure"


class NotEnabled(NsError):
    """The command is in the contract but not in this version (stage 2), or not built yet."""

    code = 9
    name = "not_enabled"
