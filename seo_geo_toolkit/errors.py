"""Error raised when a check cannot run. The message is safe to show to the user."""


class ToolkitError(Exception):
    """Bad input, unreadable file, page that did not answer, missing extra."""
