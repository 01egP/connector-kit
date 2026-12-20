"""Error types. Everything a user can cause is a `ConnectorKitError`; the CLI prints it without a traceback.

Exit codes follow the CLI contract: 1 for a config problem, 2 for a run problem.
"""

from __future__ import annotations


class ConnectorKitError(Exception):
    """Base class for errors reported to the user as a clean message."""

    exit_code = 2


class ConfigError(ConnectorKitError):
    """The spec is invalid or points to something that cannot be used."""

    exit_code = 1


class NotYetAvailable(ConfigError):
    """A planned part (recipe, capability, format, fork) was requested before the version that delivers it."""

    def __init__(self, what: str, version: str) -> None:
        self.what = what
        self.version = version
        super().__init__(f"{what} is planned for {version}; not available in this version.")


class RunError(ConnectorKitError):
    """A step failed while running a recipe."""

    exit_code = 2
