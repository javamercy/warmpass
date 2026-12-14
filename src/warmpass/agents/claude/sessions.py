"""Read Claude Code's local session files (`<config>/projects/<bucket>/<id>.jsonl`).

The format is internal to Claude Code and changes between versions. Only the
fields handoff needs are validated; unknown fields and record types are ignored.
"""

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Final

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from warmpass.agents.session_files import (
    first_line,
    parse_json_lines,
    read_session_file,
)
from warmpass.handoff.base import UnreadableSessionError
from warmpass.handoff.models import SessionScan, SessionSummary

logger = logging.getLogger(__name__)

_CONVERSATION_TYPES: Final = frozenset({"user", "assistant", "attachment", "system"})

# Text Claude Code writes into user records on its own: slash-command scaffolding,
# reminders, and interruption notices. None of it was typed by the user.
_GENERATED_PROMPT_PREFIXES: Final = (
    "<command-",
    "<local-command-",
    "<system-reminder>",
    "[Request interrupted",
)


# Claude Code adds fields often; extra="ignore" keeps new versions readable.
class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str


class _ConversationRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    cwd: str
    timestamp: AwareDatetime
    is_sidechain: bool = Field(default=False, alias="isSidechain")


class _ContentBlock(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str
    text: str | None = None


class _UserMessage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    content: str | list[_ContentBlock]


class _UserRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    message: _UserMessage
    is_meta: bool = Field(default=False, alias="isMeta")
    is_compact_summary: bool = Field(default=False, alias="isCompactSummary")


class _TitleRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    custom_title: str = Field(alias="customTitle")


def claude_config_directory(*, environ: Mapping[str, str], home: Path) -> Path:
    """Return Claude Code's configuration directory: `CLAUDE_CONFIG_DIR`, else `~/.claude`."""
    configured = environ.get("CLAUDE_CONFIG_DIR")
    if configured:
        return Path(configured)
    return home / ".claude"


class ClaudeSessionStore:
    """Claude Code sessions under one configuration directory."""

    def __init__(self, config_directory: Path) -> None:
        self._projects = config_directory / "projects"

    def scan(self) -> SessionScan:
        """Return every main conversation, counting session files that could not be read."""
        sessions: list[SessionSummary] = []
        skipped = 0
        # Subagent transcripts live deeper, under <bucket>/<id>/subagents/.
        for path in sorted(self._projects.glob("*/*.jsonl")):
            if not path.is_file():
                continue
            try:
                session = _read_session(path)
            except UnreadableSessionError as exc:
                logger.debug("Skipped Claude Code session file: %s", exc)
                skipped += 1
                continue
            if session is not None:
                sessions.append(session)
        return SessionScan(sessions=sessions, skipped=skipped)


def _read_session(path: Path) -> SessionSummary | None:
    """Summarize one session file, or return None when it holds no main conversation."""
    records = parse_json_lines(read_session_file(path), path=path)
    try:
        return _summarize(path.stem, records)
    except ValidationError as exc:
        raise UnreadableSessionError(
            f"{path} has records Warmpass does not understand "
            f"({exc.error_count()} validation errors)"
        ) from exc


def _summarize(session_id: str, records: list[object]) -> SessionSummary | None:
    directory: str | None = None
    last_activity: AwareDatetime | None = None
    custom_title: str | None = None
    first_prompt: str | None = None

    for raw in records:
        record_type = _Record.model_validate(raw).type
        if record_type == "custom-title":
            custom_title = _TitleRecord.model_validate(raw).custom_title
            continue
        if record_type not in _CONVERSATION_TYPES:
            continue
        conversation = _ConversationRecord.model_validate(raw)
        if conversation.is_sidechain:
            continue
        directory = conversation.cwd
        if last_activity is None or conversation.timestamp > last_activity:
            last_activity = conversation.timestamp
        if record_type == "user" and first_prompt is None:
            first_prompt = _typed_prompt(_UserRecord.model_validate(raw))

    if directory is None or last_activity is None or first_prompt is None:
        return None
    title = first_line(custom_title) if custom_title is not None else None
    return SessionSummary(
        id=session_id,
        directory=Path(directory),
        last_activity=last_activity,
        title=title or first_prompt,
    )


def _typed_prompt(record: _UserRecord) -> str | None:
    """Return the first line of what the user typed, or None for generated records."""
    if record.is_meta or record.is_compact_summary:
        return None
    content = record.message.content
    if isinstance(content, str):
        text = content
    else:
        if any(block.type == "tool_result" for block in content):
            return None
        texts = [block.text for block in content if block.type == "text" and block.text]
        if not texts:
            return None
        text = texts[0]
    if text.lstrip().startswith(_GENERATED_PROMPT_PREFIXES):
        return None
    return first_line(text)
