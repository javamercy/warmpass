"""Read Codex's local rollout files (`<CODEX_HOME>/sessions/YYYY/MM/DD/rollout-*.jsonl[.zst]`).

The format is internal to Codex and changes between versions. Only the fields
handoff needs are validated; unknown fields and record types are ignored.
"""

import logging
from collections.abc import Mapping
from compression import zstd
from pathlib import Path
from typing import Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from warmpass.agents.session_files import (
    first_line,
    parse_json_lines,
    read_session_file,
)
from warmpass.handoff.base import UnreadableSessionError
from warmpass.handoff.models import SessionScan, SessionSummary

logger = logging.getLogger(__name__)

_ROLLOUT_SUFFIXES: Final = (".jsonl", ".jsonl.zst")


# Codex adds fields often; extra="ignore" keeps new versions readable.
class _Line(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    timestamp: AwareDatetime
    type: str


class _SessionMeta(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str
    cwd: str
    # A string for threads the user started (cli, vscode, exec); an object for
    # threads Codex spawned itself, such as subagents and reviewers.
    source: str | dict[str, object]


class _SessionMetaLine(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: Literal["session_meta"]
    payload: _SessionMeta


class _TextBlock(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str
    text: str | None = None


class _Item(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str


class _UserMessageItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    content: list[_TextBlock]


class _EventPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str
    item: dict[str, object] | None = None


class _EventLine(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    payload: _EventPayload


class _ThreadName(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str
    thread_name: str


def codex_home_directory(*, environ: Mapping[str, str], home: Path) -> Path:
    """Return Codex's home directory: `CODEX_HOME`, else `~/.codex`."""
    configured = environ.get("CODEX_HOME")
    if configured:
        return Path(configured)
    return home / ".codex"


class CodexSessionStore:
    """Codex threads under one Codex home; archived threads are not included."""

    def __init__(self, codex_home: Path) -> None:
        self._codex_home = codex_home

    def scan(self) -> SessionScan:
        """Return every thread the user started, counting files that could not be read."""
        skipped = 0
        thread_names: dict[str, str] = {}
        try:
            thread_names = self._read_thread_names()
        except UnreadableSessionError as exc:
            logger.debug("Skipped Codex thread names: %s", exc)
            skipped += 1

        sessions: list[SessionSummary] = []
        for path in sorted((self._codex_home / "sessions").rglob("rollout-*")):
            if not path.name.endswith(_ROLLOUT_SUFFIXES) or not path.is_file():
                continue
            try:
                session = _read_rollout(path, thread_names)
            except UnreadableSessionError as exc:
                logger.debug("Skipped Codex rollout: %s", exc)
                skipped += 1
                continue
            if session is not None:
                sessions.append(session)
        return SessionScan(sessions=sessions, skipped=skipped)

    def _read_thread_names(self) -> dict[str, str]:
        """Return the names users gave threads; a later entry for a thread wins."""
        path = self._codex_home / "session_index.jsonl"
        if not path.is_file():
            return {}
        records = parse_json_lines(read_session_file(path), path=path)
        try:
            entries = [_ThreadName.model_validate(record) for record in records]
        except ValidationError as exc:
            raise UnreadableSessionError(
                f"{path} has entries Warmpass does not understand"
            ) from exc
        return {entry.id: entry.thread_name for entry in entries}


def _read_rollout(path: Path, thread_names: Mapping[str, str]) -> SessionSummary | None:
    """Summarize one rollout, or return None when it is not a user conversation."""
    data = read_session_file(path)
    if path.name.endswith(".zst"):
        try:
            data = zstd.decompress(data)
        except zstd.ZstdError as exc:
            raise UnreadableSessionError(f"{path} is not valid zstd data") from exc
    records = parse_json_lines(data, path=path)
    try:
        return _summarize(records, thread_names)
    except ValidationError as exc:
        raise UnreadableSessionError(
            f"{path} has records Warmpass does not understand "
            f"({exc.error_count()} validation errors)"
        ) from exc


def _summarize(
    records: list[object], thread_names: Mapping[str, str]
) -> SessionSummary | None:
    if not records:
        return None
    meta = _SessionMetaLine.model_validate(records[0]).payload
    if not isinstance(meta.source, str):
        return None

    last_activity: AwareDatetime | None = None
    first_message: str | None = None
    for raw in records:
        line = _Line.model_validate(raw)
        if last_activity is None or line.timestamp > last_activity:
            last_activity = line.timestamp
        if first_message is None and line.type == "event_msg":
            first_message = _typed_message(_EventLine.model_validate(raw).payload)

    if last_activity is None or first_message is None:
        return None
    named = thread_names.get(meta.id)
    title = first_line(named) if named is not None else None
    return SessionSummary(
        id=meta.id,
        directory=Path(meta.cwd),
        last_activity=last_activity,
        title=title or first_message,
    )


def _typed_message(payload: _EventPayload) -> str | None:
    """Return the first line of a message the user typed, or None for other events."""
    if payload.type != "item_completed" or payload.item is None:
        return None
    if _Item.model_validate(payload.item).type != "UserMessage":
        return None
    content = _UserMessageItem.model_validate(payload.item).content
    texts = [block.text for block in content if block.type == "text" and block.text]
    if not texts:
        return None
    return first_line(texts[0])
