"""Models describing agents, sessions, normalized conversations, and handoff outcomes."""

from enum import StrEnum
from pathlib import Path
from typing import Literal, override

from pydantic import AwareDatetime, BaseModel, ConfigDict


class HandoffAgent(StrEnum):
    """Agents handoff supports; values are the public `AgentType` CLI spellings."""

    CLAUDE = "claude"
    CODEX = "codex"


class HandoffErrorCode(StrEnum):
    """Stable error codes emitted by `handoff --json` on failure."""

    SAME_AGENT = "same_agent"
    AGENT_NOT_INSTALLED = "agent_not_installed"
    UNSUPPORTED_VERSION = "unsupported_version"
    NO_SESSION = "no_session"
    UNREADABLE_SESSION = "unreadable_session"
    DIRECTORY_MISSING = "directory_missing"
    WRITE_FAILED = "write_failed"


class AgentVersion(BaseModel):
    """Parsed semantic version of an installed coding agent CLI."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    major: int
    minor: int
    patch: int

    def as_tuple(self) -> tuple[int, int, int]:
        """Return `(major, minor, patch)` for range comparisons."""
        return (self.major, self.minor, self.patch)

    @override
    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"


class VersionRange(BaseModel):
    """Half-open supported version range `[minimum, maximum_exclusive)`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    minimum: tuple[int, int, int]
    maximum_exclusive: tuple[int, int, int]

    def contains(self, version: AgentVersion) -> bool:
        """Return True when `version` lies within the supported range."""
        return self.minimum <= version.as_tuple() < self.maximum_exclusive

    @override
    def __str__(self) -> str:
        lo = ".".join(str(part) for part in self.minimum)
        hi = ".".join(str(part) for part in self.maximum_exclusive)
        return f">={lo}, <{hi}"


class SessionSummary(BaseModel):
    """One source session as `handoff list` shows it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    directory: Path
    last_activity: AwareDatetime
    title: str


class SessionScan(BaseModel):
    """The sessions found in an agent's store, and how many files could not be read."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sessions: list[SessionSummary]
    skipped: int


class UserTextItem(BaseModel):
    """A text message typed by the user."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["user_text"] = "user_text"
    text: str
    timestamp: AwareDatetime


class AssistantTextItem(BaseModel):
    """A text reply written by the assistant."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["assistant_text"] = "assistant_text"
    text: str
    timestamp: AwareDatetime


class ToolCallItem(BaseModel):
    """A completed tool invocation and its recorded output."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["tool_call"] = "tool_call"
    call_id: str
    name: str
    arguments: dict[str, object]
    result: str
    is_error: bool
    timestamp: AwareDatetime


class LabeledTextItem(BaseModel):
    """Source content with no native target structure, rendered as labeled text."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["labeled_text"] = "labeled_text"
    label: str
    text: str
    role: Literal["user", "assistant"] = "assistant"
    timestamp: AwareDatetime


class DroppedItem(BaseModel):
    """Binary or unrepresentable content replaced by a labeled placeholder."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["dropped"] = "dropped"
    label: str
    description: str
    role: Literal["user", "assistant"] = "user"
    timestamp: AwareDatetime


type ConversationItem = (
    UserTextItem | AssistantTextItem | ToolCallItem | LabeledTextItem | DroppedItem
)


class ConversationTurn(BaseModel):
    """One completed user-to-assistant turn in original item order."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    items: list[ConversationItem]


class SourceConversation(BaseModel):
    """Normalized completed conversation read from a source agent session."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: HandoffAgent
    session_id: str
    directory: Path
    turns: list[ConversationTurn]
    dropped_in_progress_turn: bool
    title: str | None = None

    @property
    def rendered_as_text_count(self) -> int:
        """Count items rendered as labeled text across all completed turns."""
        return sum(
            1
            for turn in self.turns
            for item in turn.items
            if isinstance(item, LabeledTextItem)
        )

    @property
    def dropped_count(self) -> int:
        """Count unrepresentable items replaced by placeholders across all completed turns."""
        return sum(
            1
            for turn in self.turns
            for item in turn.items
            if isinstance(item, DroppedItem)
        )


class HandoffResult(BaseModel):
    """Outcome reported after creating a target session."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_agent: HandoffAgent
    source_session_id: str
    source_picked_by_default: bool
    source_directory: Path
    target_agent: HandoffAgent
    target_session_id: str
    resume_command: str
    model: str | None
    rendered_as_text_count: int
    dropped_count: int
    in_progress_turn_left_out: bool
    desktop_refresh_note: str


class HandoffFailure(BaseModel):
    """Structured failure object emitted on stdout when `--json` is set."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: HandoffErrorCode
    message: str
    candidates: list[SessionSummary] = []
    retry_command: str | None = None
    leftover_paths: list[Path] = []
