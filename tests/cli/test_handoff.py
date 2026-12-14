"""End-to-end tests of `warmpass handoff list` against fake agent stores in the test home."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tests.support.session_stores import seed_malformed_session, seed_session
from warmpass.cli.main import app
from warmpass.handoff.models import HandoffAgent

runner = CliRunner()

OLDER_ID = "11111111-1111-4111-8111-111111111111"
NEWER_ID = "22222222-2222-4222-8222-222222222222"
OTHER_DIR_ID = "33333333-3333-4333-8333-333333333333"

OLDER_ACTIVITY = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)
NEWER_ACTIVITY = datetime(2026, 12, 11, 18, 5, tzinfo=UTC)
OTHER_DIR_ACTIVITY = datetime(2026, 12, 11, 20, 0, tzinfo=UTC)


@pytest.fixture
def home() -> Path:
    return Path.home()


@pytest.fixture
def directories(tmp_path: Path) -> tuple[Path, Path]:
    alpha = tmp_path / "work" / "alpha project"
    beta = tmp_path / "work" / "beta"
    alpha.mkdir(parents=True)
    beta.mkdir(parents=True)
    return alpha.resolve(), beta.resolve()


@pytest.fixture(params=list(HandoffAgent), ids=str)
def agent(request: pytest.FixtureRequest) -> HandoffAgent:
    assert isinstance(request.param, HandoffAgent)
    return request.param


@pytest.fixture
def two_directory_store(
    agent: HandoffAgent, home: Path, directories: tuple[Path, Path]
) -> None:
    """Two sessions in alpha (the newer one started first) and one in beta."""
    alpha, beta = directories
    seed_session(
        agent,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Fix the flaky login test\nIt fails on CI only.",
        started=datetime(2026, 12, 9, 8, 0, tzinfo=UTC),
        last_activity=NEWER_ACTIVITY,
    )
    seed_session(
        agent,
        home,
        session_id=OLDER_ID,
        cwd=alpha,
        prompt="Add a README",
        started=datetime(2026, 12, 10, 9, 0, tzinfo=UTC),
        last_activity=OLDER_ACTIVITY,
    )
    seed_session(
        agent,
        home,
        session_id=OTHER_DIR_ID,
        cwd=beta,
        prompt="Profile the importer",
        started=datetime(2026, 12, 11, 19, 0, tzinfo=UTC),
        last_activity=OTHER_DIR_ACTIVITY,
    )


def local_minute(moment: datetime) -> str:
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


@pytest.mark.usefixtures("two_directory_store")
def test_list_prints_only_current_directory_sessions_newest_first(
    agent: HandoffAgent,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC1: only the current directory's sessions print, newest first, with ID, directory, time, and title."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)

    result = runner.invoke(app, ["handoff", "list", "--from", agent.value])

    assert result.exit_code == 0, result.output
    newer, older = result.stdout.splitlines()
    assert newer.startswith(NEWER_ID)
    assert str(alpha) in newer
    assert local_minute(NEWER_ACTIVITY) in newer
    assert newer.endswith("Fix the flaky login test")
    assert older.startswith(OLDER_ID)
    assert local_minute(OLDER_ACTIVITY) in older
    assert older.endswith("Add a README")
    assert OTHER_DIR_ID not in result.output


@pytest.mark.usefixtures("two_directory_store")
def test_list_all_dirs_includes_sessions_from_every_directory(
    agent: HandoffAgent,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC2: --all-dirs prints sessions from both directories, newest first."""
    alpha, beta = directories
    monkeypatch.chdir(alpha)

    result = runner.invoke(
        app, ["handoff", "list", "--from", agent.value, "--all-dirs"]
    )

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert [line[:36] for line in lines] == [OTHER_DIR_ID, NEWER_ID, OLDER_ID]
    assert str(beta) in lines[0]


def test_list_with_empty_store_says_none_and_exits_zero(
    agent: HandoffAgent, directories: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC3: an empty store reports no sessions and exits 0."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)

    result = runner.invoke(app, ["handoff", "list", "--from", agent.value], input="")

    assert result.exit_code == 0, result.output
    assert f"No {agent.value} sessions found" in result.stdout
    assert str(alpha) in result.stdout


@pytest.mark.usefixtures("two_directory_store")
def test_list_json_prints_one_object_with_sessions_newest_first(
    agent: HandoffAgent,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC16 (list): stdout is exactly one JSON object holding the listed sessions."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)

    result = runner.invoke(app, ["handoff", "list", "--from", agent.value, "--json"])

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {
        "sessions": [
            {
                "id": NEWER_ID,
                "directory": str(alpha),
                "last_activity": "2026-12-11T18:05:00Z",
                "title": "Fix the flaky login test",
            },
            {
                "id": OLDER_ID,
                "directory": str(alpha),
                "last_activity": "2026-12-10T09:30:00Z",
                "title": "Add a README",
            },
        ],
        "skipped": 0,
    }


@pytest.mark.parametrize(
    "extra_args",
    [
        pytest.param([], id="current-dir"),
        pytest.param(["--all-dirs"], id="all-dirs"),
    ],
)
def test_list_json_with_empty_store_prints_one_object(
    agent: HandoffAgent,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    extra_args: list[str],
) -> None:
    """AC16 (list): an empty listing is still exactly one JSON object."""
    monkeypatch.chdir(directories[0])

    result = runner.invoke(
        app, ["handoff", "list", "--from", agent.value, "--json", *extra_args]
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == {"sessions": [], "skipped": 0}


def test_list_reports_unreadable_session_files_on_stderr_and_in_json(
    home: Path, directories: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unreadable files are skipped, counted on stderr and in JSON, and do not fail the list."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Readable",
        started=datetime(2026, 12, 9, 8, 0, tzinfo=UTC),
        last_activity=NEWER_ACTIVITY,
    )
    broken = home / ".claude" / "projects" / "-broken" / f"{OLDER_ID}.jsonl"
    broken.parent.mkdir(parents=True)
    broken.write_text("{not json\n{}\n", encoding="utf-8")

    text = runner.invoke(app, ["handoff", "list", "--from", "claude"])
    as_json = runner.invoke(app, ["handoff", "list", "--from", "claude", "--json"])

    assert text.exit_code == 0, text.output
    assert text.stdout.startswith(NEWER_ID)
    assert "Skipped 1 session file" in text.stderr
    assert as_json.exit_code == 0, as_json.output
    assert json.loads(as_json.stdout)["skipped"] == 1


def test_list_never_logs_session_content(
    agent: HandoffAgent,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R26: session content never appears in logs or stderr, even for malformed files."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    secret = "TOP-SECRET-SESSION-PAYLOAD-98765"
    seed_session(
        agent,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt=f"Prompt with {secret}",
        started=datetime(2026, 12, 9, 8, 0, tzinfo=UTC),
        last_activity=NEWER_ACTIVITY,
    )
    seed_malformed_session(agent, home, session_id=OLDER_ID, payload=secret)

    with caplog.at_level(logging.DEBUG):
        result = runner.invoke(app, ["handoff", "list", "--from", agent.value])

    assert result.exit_code == 0, result.output
    assert secret not in caplog.text
    assert secret not in result.stderr


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(["handoff", "list"], id="missing-from"),
        pytest.param(["handoff", "list", "--from", "antigravity"], id="unsupported"),
        pytest.param(["handoff", "list", "--from", "claude", "--bogus"], id="unknown"),
    ],
)
def test_list_usage_errors_exit_two(args: list[str]) -> None:
    result = runner.invoke(app, args)

    assert result.exit_code == 2
    assert result.stdout == ""
