"""Test reading a full Claude Code conversation into normalized turns."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.support.session_stores import (
    claude_assistant,
    claude_metadata,
    claude_title,
    claude_user,
    write_claude_session,
)
from warmpass.agents.claude.reader import ClaudeConversationReader
from warmpass.handoff.base import HandoffError
from warmpass.handoff.models import (
    AssistantTextItem,
    DroppedItem,
    HandoffAgent,
    HandoffErrorCode,
    LabeledTextItem,
    ToolCallItem,
    UserTextItem,
)

SESSION_ID = "0b7e0c52-2f0e-4a51-9d55-6f1c1b8a9e01"
T1 = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 11, 9, 1, tzinfo=UTC)
T3 = datetime(2026, 12, 11, 9, 2, tzinfo=UTC)
T4 = datetime(2026, 12, 11, 9, 3, tzinfo=UTC)
T5 = datetime(2026, 12, 11, 9, 4, tzinfo=UTC)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    return path


def reader(home: Path) -> ClaudeConversationReader:
    return ClaudeConversationReader(home / ".claude")


def _row(
    *,
    uuid: str,
    parent_uuid: str | None,
    record: dict[str, object],
) -> dict[str, object]:
    return {**record, "uuid": uuid, "parentUuid": parent_uuid}


def test_reads_messages_tools_thinking_events_and_images_in_order(
    home: Path, project: Path
) -> None:
    """AC7: mapped items keep native structure, unmapped items become labeled text, images are dropped."""
    write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=project,
        records=[
            claude_metadata(session_id=SESSION_ID),
            _row(
                uuid="u1",
                parent_uuid=None,
                record=claude_user(
                    [
                        {
                            "type": "text",
                            "text": "Inspect this screenshot and run tests",
                        },
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": "iVBORw0KGgo=",
                            },
                        },
                    ],
                    cwd=project,
                    at=T1,
                    session_id=SESSION_ID,
                ),
            ),
            _row(
                uuid="s1",
                parent_uuid="u1",
                record={
                    "type": "system",
                    "subtype": "compact_boundary",
                    "content": "Conversation compacted",
                    "cwd": str(project),
                    "timestamp": "2026-12-11T09:00:30Z",
                    "isSidechain": False,
                    "sessionId": SESSION_ID,
                    "unknownFutureField": {"nested": True},
                },
            ),
            _row(
                uuid="a1",
                parent_uuid="s1",
                record={
                    **claude_assistant("", cwd=project, at=T2, session_id=SESSION_ID),
                    "message": {
                        "model": "claude-test",
                        "id": "msg_1",
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {
                                "type": "thinking",
                                "thinking": "Let me run pytest first.",
                                "signature": "sig_abc",
                            },
                            {
                                "type": "tool_use",
                                "id": "toolu_1",
                                "name": "Bash",
                                "input": {"command": "pytest -q"},
                            },
                        ],
                        "stop_reason": "tool_use",
                    },
                },
            ),
            _row(
                uuid="u2",
                parent_uuid="a1",
                record=claude_user(
                    [
                        {
                            "type": "tool_result",
                            "tool_use_id": "toolu_1",
                            "content": "42 passed",
                            "is_error": False,
                        }
                    ],
                    cwd=project,
                    at=T3,
                    session_id=SESSION_ID,
                ),
            ),
            _row(
                uuid="a2",
                parent_uuid="u2",
                record=claude_assistant(
                    "All 42 tests passed.", cwd=project, at=T4, session_id=SESSION_ID
                ),
            ),
        ],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="2.1.332")

    assert conversation.agent is HandoffAgent.CLAUDE
    assert conversation.session_id == SESSION_ID
    assert conversation.directory == project
    assert conversation.dropped_in_progress_turn is False
    assert conversation.rendered_as_text_count == 2
    assert conversation.dropped_count == 1

    (turn,) = conversation.turns
    assert [type(item) for item in turn.items] == [
        UserTextItem,
        DroppedItem,
        LabeledTextItem,
        LabeledTextItem,
        ToolCallItem,
        AssistantTextItem,
    ]
    assert isinstance(turn.items[0], UserTextItem)
    assert turn.items[0].text == "Inspect this screenshot and run tests"
    assert isinstance(turn.items[1], DroppedItem)
    assert "image" in turn.items[1].label.lower()
    assert isinstance(turn.items[2], LabeledTextItem)
    assert "Conversation compacted" in turn.items[2].text
    assert isinstance(turn.items[3], LabeledTextItem)
    assert turn.items[3].text == "Let me run pytest first."
    assert isinstance(turn.items[4], ToolCallItem)
    assert turn.items[4].name == "Bash"
    assert turn.items[4].arguments == {"command": "pytest -q"}
    assert turn.items[4].result == "42 passed"
    assert turn.items[4].is_error is False
    assert isinstance(turn.items[5], AssistantTextItem)
    assert turn.items[5].text == "All 42 tests passed."


def test_in_progress_last_turn_with_unresolved_tool_call_is_left_out(
    home: Path, project: Path
) -> None:
    """AC8: a last turn with a tool call lacking a result is omitted and flagged."""
    write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=project,
        records=[
            _row(
                uuid="u1",
                parent_uuid=None,
                record=claude_user(
                    "First question", cwd=project, at=T1, session_id=SESSION_ID
                ),
            ),
            _row(
                uuid="a1",
                parent_uuid="u1",
                record=claude_assistant(
                    "First answer", cwd=project, at=T2, session_id=SESSION_ID
                ),
            ),
            _row(
                uuid="u2",
                parent_uuid="a1",
                record=claude_user(
                    "Run slow command", cwd=project, at=T3, session_id=SESSION_ID
                ),
            ),
            _row(
                uuid="a2",
                parent_uuid="u2",
                record={
                    **claude_assistant("", cwd=project, at=T4, session_id=SESSION_ID),
                    "message": {
                        "model": "claude-test",
                        "id": "msg_2",
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "toolu_pending",
                                "name": "Bash",
                                "input": {"command": "sleep 60"},
                            }
                        ],
                        "stop_reason": "tool_use",
                    },
                },
            ),
        ],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="2.1.332")

    assert conversation.dropped_in_progress_turn is True
    (turn,) = conversation.turns
    assert [type(item) for item in turn.items] == [UserTextItem, AssistantTextItem]
    assert isinstance(turn.items[0], UserTextItem)
    assert turn.items[0].text == "First question"


def test_follows_latest_parent_chain_and_ignores_abandoned_branch(
    home: Path, project: Path
) -> None:
    write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=project,
        records=[
            _row(
                uuid="u1",
                parent_uuid=None,
                record=claude_user("Start", cwd=project, at=T1, session_id=SESSION_ID),
            ),
            _row(
                uuid="a-old",
                parent_uuid="u1",
                record=claude_assistant(
                    "Abandoned branch", cwd=project, at=T2, session_id=SESSION_ID
                ),
            ),
            _row(
                uuid="a-new",
                parent_uuid="u1",
                record=claude_assistant(
                    "Active branch", cwd=project, at=T3, session_id=SESSION_ID
                ),
            ),
        ],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="2.1.332")

    (turn,) = conversation.turns
    assert isinstance(turn.items[1], AssistantTextItem)
    assert turn.items[1].text == "Active branch"


def test_unreadable_source_fails_naming_agent_and_version(
    home: Path, project: Path
) -> None:
    """AC13 (R24): malformed Claude source fails with unreadable_session naming claude and its version."""
    broken = home / ".claude" / "projects" / "-repo" / f"{SESSION_ID}.jsonl"
    broken.parent.mkdir(parents=True)
    broken.write_text('{"type": "user", "cwd": 99}\n', encoding="utf-8")

    with pytest.raises(HandoffError) as exc_info:
        reader(home).read(SESSION_ID, agent_version="2.1.332")

    assert exc_info.value.code is HandoffErrorCode.UNREADABLE_SESSION
    assert "claude" in str(exc_info.value)
    assert "2.1.332" in str(exc_info.value)


def test_reads_latest_custom_title_as_session_name(home: Path, project: Path) -> None:
    """R32: explicit custom-title records carry the latest session name onto SourceConversation."""
    write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=project,
        records=[
            _row(
                uuid="u1",
                parent_uuid=None,
                record=claude_user(
                    "Fix auth", cwd=project, at=T1, session_id=SESSION_ID
                ),
            ),
            claude_title("Initial Name", session_id=SESSION_ID),
            _row(
                uuid="a1",
                parent_uuid="u1",
                record=claude_assistant(
                    "Fixed.", cwd=project, at=T2, session_id=SESSION_ID
                ),
            ),
            claude_title("Final Name\nsecond line", session_id=SESSION_ID),
        ],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="2.1.332")

    assert conversation.title == "Final Name"


def test_unnamed_claude_session_has_no_title(home: Path, project: Path) -> None:
    """R32: a session without an explicit name leaves SourceConversation.title as None."""
    write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=project,
        records=[
            _row(
                uuid="u1",
                parent_uuid=None,
                record=claude_user(
                    "Fix auth", cwd=project, at=T1, session_id=SESSION_ID
                ),
            ),
            _row(
                uuid="a1",
                parent_uuid="u1",
                record=claude_assistant(
                    "Fixed.", cwd=project, at=T2, session_id=SESSION_ID
                ),
            ),
        ],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="2.1.332")

    assert conversation.title is None
