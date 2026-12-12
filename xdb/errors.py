class XdbError(Exception):
    """A user-facing error: bad syntax, missing table, wrong type, and so on.

    The message is shown to the user as-is, so it should be clear and helpful.
    """


class PermissionDenied(XdbError):
    """The account's role does not allow this command (the API answers 403)."""
