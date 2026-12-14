"""Interfaces and error types for reading source sessions and writing target sessions."""

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Protocol

from warmpass.errors import WarmpassError
from warmpass.handoff.models import (
    HandoffErrorCode,
    SessionScan,
    SessionSummary,
    SourceConversation,
)


class HandoffError(WarmpassError):
    """Error raised when a handoff operation fails with a stable contract code."""

    def __init__(
        self,
        message: str,
        *,
        code: HandoffErrorCode,
        candidates: Sequence[SessionSummary] = (),
        retry_command: str | None = None,
        leftover_paths: Sequence[Path] = (),
    ) -> None:
        super().__init__(message)
        self.code = code
        self.candidates = tuple(candidates)
        self.retry_command = retry_command
        self.leftover_paths = tuple(leftover_paths)


class UnreadableSessionError(HandoffError):
    """An agent's session file exists but its content is not understood."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code=HandoffErrorCode.UNREADABLE_SESSION)


class SessionStore(Protocol):
    """An agent's local session storage, read without running the agent."""

    def scan(self) -> SessionScan:
        """Return every conversation in the store, unordered, counting files that could not be read."""
        ...


class ConversationReader(Protocol):
    """Read a source agent's full session into normalized completed turns."""

    def read(self, session_id: str, *, agent_version: str) -> SourceConversation:
        """Load the session by ID without modifying source files, or raise HandoffError."""
        ...


class TargetSessionWriter(Protocol):
    """Create a new, idle native session in a target agent's local storage."""

    def write(
        self,
        conversation: SourceConversation,
        *,
        title: str,
        provenance: str,
        model: str | None,
        handoff_time: datetime,
        agent_version: str,
    ) -> str:
        """Write a new target session and return its ID, or raise HandoffError(WRITE_FAILED)."""
        ...
