"""What each role may do.

    admin   everything on their own databases, plus managing user accounts
    user    everything on their own databases
    viewer  read-only: look at data and export it, but change nothing

A role of None means "no restriction" (used when xdb is used as a plain library and in tests).
Nobody can open another person's databases: each user has a private folder (see Session.for_user).
"""
from ..errors import PermissionDenied, XdbError

ROLES = ("admin", "user", "viewer")

READ_ONLY_COMMANDS = {"use", "exit_db", "show_databases", "show_tables", "show_indexes",
                      "describe", "select", "count", "explain", "export"}


def check(role, kind):
    if role in (None, "admin", "user"):
        return
    if role == "viewer":
        if kind not in READ_ONLY_COMMANDS:
            raise PermissionDenied(f"Your account is read-only (viewer), so {kind.replace('_', ' ').upper()} is not allowed.")
        return
    raise PermissionDenied(f"Your account has an unknown role '{role}', so no commands are allowed. Ask an admin to fix it.")
