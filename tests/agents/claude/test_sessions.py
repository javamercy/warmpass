"""Test reading Claude Code's local session files without running Claude Code."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.support.session_stores import (
    claude_assistant,
    claude_metadata,
    claude_title,
    claude_user,
    write_claude_session,
    write_jsonl,
)
from warmpass.agents.claude.sessions import (
    ClaudeSessionStore,
    claude_config_directory,
)

SESSION_ID = "0b7e0c52-2f0e-4a51-9d55-6f1c1b8a9e01"
T1 = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 11, 9, 5, tzinfo=UTC)
T3 = datetime(2026, 12, 11, 9, 9, tzinfo=UTC)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return tmp_path / "repo"


def scan(home: Path) -> ClaudeSessionStore:
    return ClaudeSessionStore(home / ".claude")


def test_session_has_id_directory_newest_time_and_latest_custom_title(
    home: Path, project: Path
) -> None:
    write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=project,
        records=[
            claude_metadata(session_id=SESSION_ID),
            claude_user("Fix the bug", cwd=project, at=T1, session_id=SESSION_ID),
            claude_title("First title", session_id=SESSION_ID),
            claude_assistant("Done.", cwd=project, at=T3, session_id=SESSION_ID),
            claude_user("Thanks", cwd=project, at=T2, session_id=SESSION_ID),
            claude_title("Renamed title", session_id=SESSION_ID),
        ],
    )

    result = scan(home).scan()

    (session,) = result.sessions
    assert session.id == SESSION_ID
    assert session.directory == project
    assert session.last_activity == T3
    assert session.title == "Renamed title"
    assert result.skipped == 0


def test_untitled_session_uses_first_typed_prompt_cut_to_one_line(
    home: Path, project: Path
) -> None:
    write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=project,
        records=[
            claude_user(
                "<local-command-caveat>Caveat</local-command-caveat>",
                cwd=project,
                at=T1,
                session_id=SESSION_ID,
                is_meta=True,
            ),
            claude_user(
                "<command-name>/model</command-name>",
                cwd=project,
                at=T1,
                session_id=SESSION_ID,
            ),
            claude_user(
                "<local-command-stdout>Set model</local-command-stdout>",
                cwd=project,
                at=T1,
                session_id=SESSION_ID,
            ),
            claude_user(
                [{"type": "text", "text": "\n  Port the parser\nto Rust please"}],
                cwd=project,
                at=T2,
                session_id=SESSION_ID,
            ),
            claude_user(
                [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}],
                cwd=project,
                at=T3,
                session_id=SESSION_ID,
            ),
        ],
    )

    (session,) = scan(home).scan().sessions

    assert session.title == "Port the parser"


def test_session_moved_with_cd_reports_its_latest_directory(
    home: Path, project: Path, tmp_path: Path
) -> None:
    moved_to = tmp_path / "elsewhere"
    write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=moved_to,
        records=[
            claude_user("Start", cwd=project, at=T1, session_id=SESSION_ID),
            {
                "type": "relocated",
                "relocatedCwd": str(moved_to),
                "sessionId": SESSION_ID,
            },
            claude_user("Continue", cwd=moved_to, at=T2, session_id=SESSION_ID),
        ],
    )

    (session,) = scan(home).scan().sessions

    assert session.directory == moved_to


def test_files_without_a_main_conversation_are_not_sessions(
    home: Path, project: Path
) -> None:
    write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=project,
        records=[
            claude_user(
                "Subagent task",
                cwd=project,
                at=T1,
                session_id=SESSION_ID,
                is_sidechain=True,
            )
        ],
    )
    write_claude_session(
        home,
        session_id="9f0d1a8e-0000-4000-8000-000000000002",
        cwd=project,
        records=[claude_title("Only a title", session_id="x")],
    )
    write_jsonl(
        home
        / ".claude"
        / "projects"
        / "-repo"
        / SESSION_ID
        / "subagents"
        / "agent-1.jsonl",
        [claude_user("Child", cwd=project, at=T1, session_id=SESSION_ID)],
    )

    result = scan(home).scan()

    assert result.sessions == []
    assert result.skipped == 0


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("{not json\n", id="malformed-line"),
        pytest.param(
            '{"type": "user", "cwd": 7, "timestamp": "x"}\n', id="wrong-shape"
        ),
        pytest.param(b"\xff\xfe\n", id="not-utf8"),
    ],
)
def test_unreadable_file_is_counted_and_others_still_listed(
    home: Path, project: Path, content: str | bytes
) -> None:
    write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=project,
        records=[claude_user("Fine", cwd=project, at=T1, session_id=SESSION_ID)],
    )
    broken = home / ".claude" / "projects" / "-broken" / "broken.jsonl"
    broken.parent.mkdir(parents=True)
    good_line = '{"type": "custom-title", "customTitle": "t", "sessionId": "s"}\n'
    data = content if isinstance(content, bytes) else content.encode()
    broken.write_bytes(data + good_line.encode())

    result = scan(home).scan()

    assert [session.id for session in result.sessions] == [SESSION_ID]
    assert result.skipped == 1


def test_partially_written_last_line_is_ignored(home: Path, project: Path) -> None:
    """A session being written right now ends in a line without its newline yet."""
    path = write_claude_session(
        home,
        session_id=SESSION_ID,
        cwd=project,
        records=[claude_user("Fine", cwd=project, at=T1, session_id=SESSION_ID)],
    )
    with path.open("a", encoding="utf-8") as file:
        file.write('{"type": "assistant", "message": {"con')

    result = scan(home).scan()

    assert [session.id for session in result.sessions] == [SESSION_ID]
    assert result.skipped == 0


def test_missing_store_has_no_sessions(home: Path) -> None:
    result = scan(home).scan()

    assert result.sessions == []
    assert result.skipped == 0


def test_config_directory_defaults_to_dot_claude_under_home(tmp_path: Path) -> None:
    assert claude_config_directory(environ={}, home=tmp_path) == tmp_path / ".claude"


def test_config_directory_honors_claude_config_dir(tmp_path: Path) -> None:
    custom = tmp_path / "custom"

    result = claude_config_directory(
        environ={"CLAUDE_CONFIG_DIR": str(custom)}, home=tmp_path
    )

    assert result == custom
