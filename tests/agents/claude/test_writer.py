"""Test writing native, idle Claude Code session JSONL files."""

import json
import os
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

import pytest

from warmpass.agents.claude.reader import ClaudeConversationReader
from warmpass.agents.claude.sessions import ClaudeSessionStore
from warmpass.agents.claude.writer import (
    ClaudeSessionWriter,
    encode_claude_project_dir,
)
from warmpass.handoff.base import HandoffError
from warmpass.handoff.models import (
    AssistantTextItem,
    ConversationTurn,
    DroppedItem,
    HandoffAgent,
    HandoffErrorCode,
    LabeledTextItem,
    SourceConversation,
    ToolCallItem,
    UserTextItem,
)

T1 = datetime(2026, 12, 14, 10, 0, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 14, 10, 0, 5, tzinfo=UTC)
PROVENANCE = (
    "[Handoff from codex session src-1 at 2026-12-14T10:00:05Z. "
    "Items rendered as text: 1. Items dropped: 1.]"
)


@pytest.fixture
def claude_config(tmp_path: Path) -> Path:
    return tmp_path / ".claude"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    return path


def sample_conversation(project: Path) -> SourceConversation:
    return SourceConversation(
        agent=HandoffAgent.CODEX,
        session_id="src-1",
        directory=project,
        turns=[
            ConversationTurn(
                items=[
                    UserTextItem(text="Run tests", timestamp=T1),
                    DroppedItem(
                        label="image",
                        description="Dropped image from codex session",
                        role="user",
                        timestamp=T1,
                    ),
                    LabeledTextItem(
                        label="Reasoning",
                        text="Checking pytest first.",
                        role="assistant",
                        timestamp=T1,
                    ),
                    ToolCallItem(
                        call_id="call_1",
                        name="exec_command",
                        arguments={"cmd": "pytest"},
                        result="1 passed",
                        is_error=False,
                        timestamp=T1,
                    ),
                    AssistantTextItem(text="All green.", timestamp=T2),
                ]
            )
        ],
        dropped_in_progress_turn=False,
    )


# JSON dicts returned by json.loads have dynamic nested values in transcript assertions.
def _read_transcript(claude_config: Path) -> tuple[Path, list[dict[str, Any]]]:
    (path,) = sorted((claude_config / "projects").glob("*/*.jsonl"))
    records: list[dict[str, Any]] = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
    ]
    return path, records


def test_writes_native_transcript_with_provenance_parent_chain_and_custom_title(
    claude_config: Path, project: Path
) -> None:
    """AC7, AC11, R32: provenance opens history, parentUuid chain links all rows, and Claude store reads it back."""
    writer = ClaudeSessionWriter(claude_config)

    target_id = writer.write(
        sample_conversation(project),
        title="Handoff from codex : src-1",
        provenance=PROVENANCE,
        model=None,
        handoff_time=T2,
        agent_version="2.1.332",
    )

    path, records = _read_transcript(claude_config)
    assert path.stem == target_id
    assert path.parent.name == encode_claude_project_dir(project)

    linked = [r for r in records if r["type"] in {"user", "assistant"}]
    assert linked[0]["parentUuid"] is None
    for previous, current in zip(linked, linked[1:], strict=False):
        assert current["parentUuid"] == previous["uuid"]
        assert current["sessionId"] == target_id
        assert current["cwd"] == str(project)
        assert current["isSidechain"] is False

    # Provenance opens history, followed by each converted item in order
    assert linked[0]["type"] == "user"
    assert linked[0]["message"]["content"] == PROVENANCE
    assert linked[1]["type"] == "user"
    assert linked[1]["message"]["content"] == "Run tests"
    assert linked[2]["type"] == "user"
    assert "image" in linked[2]["message"]["content"].lower()
    assert linked[3]["type"] == "assistant"
    assert linked[3]["message"]["content"] == [
        {"type": "text", "text": "[Reasoning] Checking pytest first."}
    ]

    # Tool call is native tool_use immediately followed by paired tool_result
    assert linked[4]["type"] == "assistant"
    assert linked[4]["message"]["stop_reason"] == "tool_use"
    tool_use = linked[4]["message"]["content"][0]
    assert tool_use["type"] == "tool_use"
    assert tool_use["name"] == "exec_command"
    assert tool_use["input"] == {"cmd": "pytest"}

    assert linked[5]["type"] == "user"
    assert linked[5]["sourceToolAssistantUUID"] == linked[4]["uuid"]
    tool_result = linked[5]["message"]["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == tool_use["id"]
    assert tool_result["content"] == "1 passed"
    assert tool_result["is_error"] is False

    assert linked[6]["type"] == "assistant"
    assert linked[6]["message"]["stop_reason"] == "end_turn"
    assert linked[6]["message"]["content"] == [{"type": "text", "text": "All green."}]

    # Session name recorded via custom-title (R32)
    titles = [r for r in records if r["type"] == "custom-title"]
    assert titles == [
        {
            "type": "custom-title",
            "customTitle": "Handoff from codex : src-1",
            "sessionId": target_id,
        }
    ]

    # S1 ClaudeSessionStore and S2 ClaudeConversationReader both read the written session back
    scan = ClaudeSessionStore(claude_config).scan()
    assert [s.id for s in scan.sessions] == [target_id]
    assert scan.sessions[0].directory == project
    assert scan.sessions[0].title == "Handoff from codex : src-1"

    round_trip = ClaudeConversationReader(claude_config).read(
        target_id, agent_version="2.1.332"
    )
    assert round_trip.title == "Handoff from codex : src-1"
    assert round_trip.directory == project


def test_model_option_is_recorded_on_assistant_messages(
    claude_config: Path, project: Path
) -> None:
    """AC11 (R20): passing --model records it unchanged on written assistant messages."""
    writer = ClaudeSessionWriter(claude_config)

    writer.write(
        sample_conversation(project),
        title="Handoff from codex : src-1",
        provenance=PROVENANCE,
        model="claude-sonnet-4-6",
        handoff_time=T2,
        agent_version="2.1.332",
    )

    _, records = _read_transcript(claude_config)
    assistant_models = {
        r["message"]["model"] for r in records if r["type"] == "assistant"
    }
    assert assistant_models == {"claude-sonnet-4-6"}


def test_long_project_path_is_truncated_with_deterministic_hash(tmp_path: Path) -> None:
    """Claude project bucket names longer than 200 chars are truncated with a stable hash suffix."""
    deep = tmp_path / ("segment-" * 35)
    encoded = encode_claude_project_dir(deep)

    assert len(encoded) < 220
    assert encoded == encode_claude_project_dir(deep)
    assert "-" in encoded[200:]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode bits")
def test_written_transcript_is_user_only_0o600(
    claude_config: Path, project: Path
) -> None:
    """AC15 (R27): any written file holding session content has mode 0o600 on macOS/Linux."""
    ClaudeSessionWriter(claude_config).write(
        sample_conversation(project),
        title="Handoff from codex : src-1",
        provenance=PROVENANCE,
        model=None,
        handoff_time=T2,
        agent_version="2.1.332",
    )

    path, _ = _read_transcript(claude_config)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


class _FailingWriter:
    def __init__(self, wrapped: IO[Any], *, fail_on_write: int) -> None:
        self._wrapped = wrapped
        self._fail_on_write = fail_on_write
        self._writes = 0

    def write(self, data: str) -> int:
        self._writes += 1
        if self._writes == self._fail_on_write:
            raise OSError("Disk error")
        return self._wrapped.write(data)

    def __enter__(self) -> _FailingWriter:
        return self

    def __exit__(self, *args: object) -> None:
        self._wrapped.close()


def test_partial_write_failure_removes_partial_file(
    claude_config: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC14 (R25): a write failing partway deletes the partial file and reports write_failed."""
    real_fdopen = os.fdopen

    def failing_fdopen(
        fd: int,
        mode: str = "r",
        encoding: str | None = None,
        newline: str | None = None,
    ) -> _FailingWriter:
        return _FailingWriter(
            real_fdopen(fd, mode, encoding=encoding, newline=newline),
            fail_on_write=3,
        )

    monkeypatch.setattr("warmpass.agents.claude.writer.os.fdopen", failing_fdopen)

    with pytest.raises(HandoffError) as exc_info:
        ClaudeSessionWriter(claude_config).write(
            sample_conversation(project),
            title="Handoff from codex : src-1",
            provenance=PROVENANCE,
            model=None,
            handoff_time=T2,
            agent_version="2.1.332",
        )

    assert exc_info.value.code is HandoffErrorCode.WRITE_FAILED
    assert exc_info.value.leftover_paths == ()
    assert list((claude_config / "projects").rglob("*.jsonl")) == []


def test_partial_write_and_failed_cleanup_reports_leftover_path(
    claude_config: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC14 (R25): when partial-file removal also fails, leftover paths are reported."""
    real_fdopen = os.fdopen

    def failing_fdopen(
        fd: int,
        mode: str = "r",
        encoding: str | None = None,
        newline: str | None = None,
    ) -> _FailingWriter:
        return _FailingWriter(
            real_fdopen(fd, mode, encoding=encoding, newline=newline),
            fail_on_write=1,
        )

    monkeypatch.setattr("warmpass.agents.claude.writer.os.fdopen", failing_fdopen)

    def fail_unlink(self: Path, *, missing_ok: bool = False) -> None:
        raise OSError("Permission denied")

    monkeypatch.setattr(Path, "unlink", fail_unlink)

    with pytest.raises(HandoffError) as exc_info:
        ClaudeSessionWriter(claude_config).write(
            sample_conversation(project),
            title="Handoff from codex : src-1",
            provenance=PROVENANCE,
            model=None,
            handoff_time=T2,
            agent_version="2.1.332",
        )

    assert exc_info.value.code is HandoffErrorCode.WRITE_FAILED
    assert len(exc_info.value.leftover_paths) == 1
    assert exc_info.value.leftover_paths[0].exists()
