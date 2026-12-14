"""Test reading Codex's local rollout files without running Codex."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.support.session_stores import (
    codex_agent_message,
    codex_injected_context,
    codex_meta,
    codex_user_message,
    write_codex_session,
    write_codex_thread_names,
    write_jsonl,
)
from warmpass.agents.codex.sessions import CodexSessionStore, codex_home_directory

SESSION_ID = "019b0a52-2f0e-7a51-9d55-6f1c1b8a9e01"
OTHER_ID = "019b0a52-2f0e-7a51-9d55-6f1c1b8a9e02"
T1 = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 11, 9, 5, tzinfo=UTC)
T3 = datetime(2026, 12, 11, 9, 9, tzinfo=UTC)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return tmp_path / "repo"


def store(home: Path) -> CodexSessionStore:
    return CodexSessionStore(home / ".codex")


def conversation(
    project: Path, *, session_id: str = SESSION_ID
) -> list[dict[str, object]]:
    return [
        codex_meta(session_id=session_id, cwd=project, at=T1),
        codex_injected_context("<environment_context>cwd</environment_context>", at=T1),
        codex_user_message("Speed up the importer\nIt takes minutes.", at=T2),
        codex_agent_message("Done.", at=T3),
    ]


@pytest.mark.parametrize("compressed", [False, True], ids=["jsonl", "zstd"])
def test_session_has_id_directory_newest_time_and_first_typed_message(
    home: Path, project: Path, compressed: bool
) -> None:
    write_codex_session(
        home,
        session_id=SESSION_ID,
        started=T1,
        records=conversation(project),
        compressed=compressed,
    )

    result = store(home).scan()

    (session,) = result.sessions
    assert session.id == SESSION_ID
    assert session.directory == project
    assert session.last_activity == T3
    assert session.title == "Speed up the importer"
    assert result.skipped == 0


def test_thread_name_is_the_title_and_the_latest_name_wins(
    home: Path, project: Path
) -> None:
    write_codex_session(
        home, session_id=SESSION_ID, started=T1, records=conversation(project)
    )
    write_codex_thread_names(
        home,
        [(SESSION_ID, "Old name"), (OTHER_ID, "Unrelated"), (SESSION_ID, "New name")],
    )

    (session,) = store(home).scan().sessions

    assert session.title == "New name"


def test_unreadable_thread_names_are_counted_and_titles_fall_back(
    home: Path, project: Path
) -> None:
    write_codex_session(
        home, session_id=SESSION_ID, started=T1, records=conversation(project)
    )
    (home / ".codex" / "session_index.jsonl").write_text(
        "{broken\n{}\n", encoding="utf-8"
    )

    result = store(home).scan()

    (session,) = result.sessions
    assert session.title == "Speed up the importer"
    assert result.skipped == 1


def test_subagent_archived_and_empty_threads_are_not_sessions(
    home: Path, project: Path
) -> None:
    write_codex_session(
        home,
        session_id=SESSION_ID,
        started=T1,
        records=[
            codex_meta(
                session_id=SESSION_ID,
                cwd=project,
                at=T1,
                source={"subagent": {"thread_spawn": {"parent_thread_id": OTHER_ID}}},
            ),
            codex_user_message("Review this", at=T2),
        ],
    )
    write_jsonl(
        home
        / ".codex"
        / "archived_sessions"
        / f"rollout-2026-12-11T09-00-00-{OTHER_ID}.jsonl",
        conversation(project, session_id=OTHER_ID),
    )
    write_codex_session(
        home,
        session_id="019b0a52-2f0e-7a51-9d55-6f1c1b8a9e03",
        started=T2,
        records=[
            codex_meta(
                session_id="019b0a52-2f0e-7a51-9d55-6f1c1b8a9e03", cwd=project, at=T2
            )
        ],
    )

    result = store(home).scan()

    assert result.sessions == []
    assert result.skipped == 0


@pytest.mark.parametrize(
    "first_line",
    [
        pytest.param("{not json", id="malformed"),
        pytest.param(
            '{"timestamp": "2026-12-11T09:00:00Z", "type": "event_msg", "payload": {}}',
            id="no-session-meta",
        ),
        pytest.param(
            '{"timestamp": "2026-12-11T09:00:00Z", "type": "session_meta", "payload": {"id": 5}}',
            id="wrong-shape",
        ),
    ],
)
def test_unreadable_rollout_is_counted_and_others_still_listed(
    home: Path, project: Path, first_line: str
) -> None:
    write_codex_session(
        home, session_id=SESSION_ID, started=T1, records=conversation(project)
    )
    broken = (
        home / ".codex" / "sessions" / "2026" / "12" / "10" / "rollout-broken.jsonl"
    )
    broken.parent.mkdir(parents=True)
    broken.write_text(first_line + "\n" + '{"type": "x"}\n', encoding="utf-8")

    result = store(home).scan()

    assert [session.id for session in result.sessions] == [SESSION_ID]
    assert result.skipped == 1


def test_corrupt_compressed_rollout_is_counted(home: Path, project: Path) -> None:
    broken = home / ".codex" / "sessions" / "2026" / "12" / "10" / "rollout-x.jsonl.zst"
    broken.parent.mkdir(parents=True)
    broken.write_bytes(b"not zstd data")

    result = store(home).scan()

    assert result.sessions == []
    assert result.skipped == 1


def test_missing_store_has_no_sessions(home: Path) -> None:
    result = store(home).scan()

    assert result.sessions == []
    assert result.skipped == 0


def test_codex_home_defaults_to_dot_codex_under_home(tmp_path: Path) -> None:
    assert codex_home_directory(environ={}, home=tmp_path) == tmp_path / ".codex"


def test_codex_home_honors_codex_home_variable(tmp_path: Path) -> None:
    custom = tmp_path / "custom"

    assert (
        codex_home_directory(environ={"CODEX_HOME": str(custom)}, home=tmp_path)
        == custom
    )
