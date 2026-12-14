"""Test choosing and ordering source sessions for `handoff list`."""

import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from warmpass.handoff.models import HandoffAgent, SessionScan, SessionSummary
from warmpass.handoff.service import (
    build_resume_command,
    desktop_refresh_note,
    format_target_session_name,
    list_sessions,
)


class FakeSessionStore:
    def __init__(self, scan: SessionScan) -> None:
        self._scan = scan

    def scan(self) -> SessionScan:
        return self._scan


def summary(session_id: str, directory: Path, day: int) -> SessionSummary:
    return SessionSummary(
        id=session_id,
        directory=directory,
        last_activity=datetime(2026, 12, day, 12, 0, tzinfo=UTC),
        title=f"title {session_id}",
    )


@pytest.fixture
def directories(tmp_path: Path) -> tuple[Path, Path]:
    alpha = tmp_path / "alpha"
    beta = tmp_path / "beta"
    alpha.mkdir()
    beta.mkdir()
    return alpha, beta


def test_current_directory_keeps_only_its_sessions_newest_first(
    directories: tuple[Path, Path],
) -> None:
    alpha, beta = directories
    store = FakeSessionStore(
        SessionScan(
            sessions=[
                summary("old", alpha, 1),
                summary("other", beta, 9),
                summary("new", alpha, 5),
            ],
            skipped=2,
        )
    )

    result = list_sessions(store, directory=alpha)

    assert [session.id for session in result.sessions] == ["new", "old"]
    assert result.skipped == 2


def test_without_directory_keeps_every_session_newest_first(
    directories: tuple[Path, Path],
) -> None:
    alpha, beta = directories
    store = FakeSessionStore(
        SessionScan(
            sessions=[summary("old", alpha, 1), summary("other", beta, 9)], skipped=0
        )
    )

    result = list_sessions(store, directory=None)

    assert [session.id for session in result.sessions] == ["other", "old"]


def test_subdirectory_and_parent_sessions_do_not_match(tmp_path: Path) -> None:
    parent = tmp_path / "repo"
    child = parent / "pkg"
    child.mkdir(parents=True)
    store = FakeSessionStore(
        SessionScan(
            sessions=[summary("parent", parent, 1), summary("child", child, 2)],
            skipped=0,
        )
    )

    result = list_sessions(store, directory=parent)

    assert [session.id for session in result.sessions] == ["parent"]


def test_trailing_separator_and_dot_segments_still_match(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    recorded = Path(str(repo / "pkg" / "..") + "/")
    store = FakeSessionStore(
        SessionScan(sessions=[summary("s", recorded, 1)], skipped=0)
    )

    result = list_sessions(store, directory=repo)

    assert [session.id for session in result.sessions] == ["s"]


@pytest.mark.skipif(
    sys.platform == "win32", reason="symlinks need privileges on Windows"
)
def test_symlinked_directory_matches_its_target(directories: tuple[Path, Path]) -> None:
    alpha, _ = directories
    link = alpha.parent / "alpha-link"
    link.symlink_to(alpha, target_is_directory=True)
    store = FakeSessionStore(
        SessionScan(
            sessions=[summary("via-link", link, 1), summary("direct", alpha, 2)],
            skipped=0,
        )
    )

    from_target = list_sessions(store, directory=alpha)
    from_link = list_sessions(store, directory=link)

    assert [session.id for session in from_target.sessions] == ["direct", "via-link"]
    assert [session.id for session in from_link.sessions] == ["direct", "via-link"]


@pytest.mark.skipif(
    sys.platform != "win32", reason="Windows paths are case-insensitive"
)
def test_directory_case_is_ignored_on_windows(directories: tuple[Path, Path]) -> None:
    alpha, _ = directories
    store = FakeSessionStore(
        SessionScan(sessions=[summary("s", Path(str(alpha).upper()), 1)], skipped=0)
    )

    result = list_sessions(store, directory=alpha)

    assert [session.id for session in result.sessions] == ["s"]


def test_target_session_name_uses_source_title_when_present() -> None:
    """R32: named source formats as 'Handoff from <agent> : <title>'."""
    name = format_target_session_name(
        source_agent=HandoffAgent.CLAUDE,
        source_session_id="abc-123",
        source_title="Auth Refactor",
    )

    assert name == "Handoff from claude : Auth Refactor"


def test_target_session_name_falls_back_to_source_session_id() -> None:
    """R32: unnamed source formats as 'Handoff from <agent> : <id>'."""
    name = format_target_session_name(
        source_agent=HandoffAgent.CLAUDE,
        source_session_id="abc-123",
        source_title=None,
    )

    assert name == "Handoff from claude : abc-123"


def test_build_resume_command_for_claude_includes_model_when_set() -> None:
    """R18 & R20: Claude resume command includes --model when provided, omits it otherwise."""
    assert build_resume_command(HandoffAgent.CLAUDE, "sid-1") == "claude --resume sid-1"
    assert (
        build_resume_command(HandoffAgent.CLAUDE, "sid-1", model="claude-sonnet-4-6")
        == "claude --resume sid-1 --model claude-sonnet-4-6"
    )
    assert (
        build_resume_command(HandoffAgent.CODEX, "tid-1", model="gpt-5")
        == "codex resume tid-1"
    )


def test_desktop_refresh_note_names_desktop_action_for_each_target() -> None:
    """R19: desktop note guides refreshing/restarting Codex app and importing CLI session in Claude Desktop."""
    codex_note = desktop_refresh_note(HandoffAgent.CODEX)
    claude_note = desktop_refresh_note(HandoffAgent.CLAUDE)

    assert "Codex desktop app" in codex_note
    assert "refresh or restart" in codex_note
    assert "Claude Desktop" in claude_note
    assert "refresh or restart" in claude_note
    assert "Import Claude Code CLI session" in claude_note
