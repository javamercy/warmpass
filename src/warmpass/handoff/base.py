"""Interface and errors for reading an agent's local sessions."""

from typing import Protocol

from warmpass.errors import WarmpassError
from warmpass.handoff.models import SessionScan


class HandoffError(WarmpassError):
    """Error raised when a handoff step fails."""


class UnreadableSessionError(HandoffError):
    """An agent's session file exists but its content is not understood."""


class SessionStore(Protocol):
    """An agent's local session storage, read without running the agent."""

    def scan(self) -> SessionScan:
        """Return every conversation in the store, unordered, counting files that could not be read."""
        ...
