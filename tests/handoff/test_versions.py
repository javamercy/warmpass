"""Test agent version parsing and supported range checks."""

import pytest

from tests.support.fakes import FakeAgentProcess
from warmpass.handoff.base import HandoffError
from warmpass.handoff.models import HandoffAgent, HandoffErrorCode
from warmpass.handoff.versions import check_agent_version, parse_agent_version


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        pytest.param("2.1.332 (Claude Code)\n", (2, 1, 332), id="claude-real"),
        pytest.param("codex-cli 0.177.3\n", (0, 177, 3), id="codex-real"),
        pytest.param(
            "WARNING: something benign\ncodex-cli 0.174.0\n",
            (0, 174, 0),
            id="warning-then-version",
        ),
    ],
)
def test_parse_agent_version_extracts_semver(
    output: str, expected: tuple[int, int, int]
) -> None:
    parsed = parse_agent_version(output)

    assert parsed is not None
    assert (parsed.major, parsed.minor, parsed.patch) == expected


@pytest.mark.parametrize("output", ["", "unknown build", "2.1"])
def test_parse_agent_version_returns_none_without_semver(output: str) -> None:
    assert parse_agent_version(output) is None


@pytest.mark.parametrize(
    ("agent", "executable", "stdout", "expected"),
    [
        pytest.param(
            HandoffAgent.CLAUDE, "claude", "2.0.0\n", "2.0.0", id="claude-min"
        ),
        pytest.param(
            HandoffAgent.CLAUDE,
            "claude",
            "2.1.332 (Claude Code)\n",
            "2.1.332",
            id="claude-current",
        ),
        pytest.param(
            HandoffAgent.CODEX,
            "codex",
            "codex-cli 0.174.0\n",
            "0.174.0",
            id="codex-min",
        ),
        pytest.param(
            HandoffAgent.CODEX,
            "codex",
            "codex-cli 0.177.3\n",
            "0.177.3",
            id="codex-current",
        ),
    ],
)
def test_supported_agent_version_returns_parsed_string(
    agent_process: FakeAgentProcess,
    agent: HandoffAgent,
    executable: str,
    stdout: str,
    expected: str,
) -> None:
    agent_process.stdout = stdout

    version = check_agent_version(agent, executable=executable)

    assert version == expected
    (call,) = agent_process.calls
    assert call.command == [executable, "--version"]


@pytest.mark.parametrize(
    ("agent", "executable", "stdout"),
    [
        pytest.param(HandoffAgent.CLAUDE, "claude", "1.9.9\n", id="claude-below"),
        pytest.param(HandoffAgent.CLAUDE, "claude", "3.0.0\n", id="claude-at-upper"),
        pytest.param(
            HandoffAgent.CODEX, "codex", "codex-cli 0.173.9\n", id="codex-below"
        ),
        pytest.param(
            HandoffAgent.CODEX, "codex", "codex-cli 1.0.0\n", id="codex-at-upper"
        ),
    ],
)
def test_unsupported_version_fails_naming_agent_and_version(
    agent_process: FakeAgentProcess,
    agent: HandoffAgent,
    executable: str,
    stdout: str,
) -> None:
    """AC13 (R23): an installed version outside the supported range fails with unsupported_version."""
    agent_process.stdout = stdout

    with pytest.raises(HandoffError) as exc_info:
        check_agent_version(agent, executable=executable)

    assert exc_info.value.code is HandoffErrorCode.UNSUPPORTED_VERSION
    assert agent.value in str(exc_info.value)
    assert stdout.strip().split()[-1] in str(exc_info.value)


def test_missing_executable_fails_with_agent_not_installed(
    agent_process: FakeAgentProcess,
) -> None:
    agent_process.error = FileNotFoundError("codex")

    with pytest.raises(HandoffError) as exc_info:
        check_agent_version(HandoffAgent.CODEX, executable="codex")

    assert exc_info.value.code is HandoffErrorCode.AGENT_NOT_INSTALLED
    assert "codex" in str(exc_info.value)
