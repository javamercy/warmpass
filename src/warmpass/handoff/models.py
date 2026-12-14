"""Models describing agents and source sessions for handoff."""

from enum import StrEnum
from pathlib import Path

from pydantic import AwareDatetime, BaseModel, ConfigDict


class HandoffAgent(StrEnum):
    """Agents handoff supports; values are the public `AgentType` CLI spellings."""

    CLAUDE = "claude"
    CODEX = "codex"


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
