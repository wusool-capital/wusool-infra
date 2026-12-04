class ProfileUnavailableError(Exception):
    """The signed-in person has no core profile to edit."""


class StaleProfileError(Exception):
    """The profile changed since the version the client holds."""
