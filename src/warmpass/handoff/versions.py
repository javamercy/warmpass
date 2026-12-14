"""Check installed coding agent versions against handoff's supported ranges."""

import re
from subprocess import CalledProcessError, TimeoutExpired
from typing import Final

from warmpass.handoff.base import HandoffError
from warmpass.handoff.models import (
    AgentVersion,
    HandoffAgent,
    HandoffErrorCode,
    VersionRange,
)
from warmpass.process import run_subprocess

_SEMVER_PATTERN: Final = re.compile(r"\b(\d+)\.(\d+)\.(\d+)\b")
_VERSION_TIMEOUT_SECONDS: Final = 15

SUPPORTED_VERSIONS: Final[dict[HandoffAgent, VersionRange]] = {
    HandoffAgent.CLAUDE: VersionRange(
        minimum=(2, 0, 0),
        maximum_exclusive=(3, 0, 0),
    ),
    HandoffAgent.CODEX: VersionRange(
        minimum=(0, 174, 0),
        maximum_exclusive=(1, 0, 0),
    ),
}


def parse_agent_version(output: str) -> AgentVersion | None:
    """Extract the first `major.minor.patch` version from CLI version output, or None."""
    match = _SEMVER_PATTERN.search(output)
    if match is None:
        return None
    return AgentVersion(
        major=int(match.group(1)),
        minor=int(match.group(2)),
        patch=int(match.group(3)),
    )


def check_agent_version(agent: HandoffAgent, *, executable: str) -> str:
    """Verify `executable` is installed and within the supported version range, returning its version string."""
    try:
        completed = run_subprocess(
            [executable, "--version"],
            check=True,
            timeout=_VERSION_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise HandoffError(
            f"Agent '{agent.value}' ('{executable}') is not installed or not on PATH.",
            code=HandoffErrorCode.AGENT_NOT_INSTALLED,
        ) from exc
    except (CalledProcessError, TimeoutExpired, OSError) as exc:
        raise HandoffError(
            f"Could not determine installed version of '{agent.value}'.",
            code=HandoffErrorCode.UNSUPPORTED_VERSION,
        ) from exc

    combined = f"{completed.stdout}\n{completed.stderr}"
    version = parse_agent_version(combined)
    if version is None:
        raise HandoffError(
            f"Could not parse version of '{agent.value}'.",
            code=HandoffErrorCode.UNSUPPORTED_VERSION,
        )

    supported = SUPPORTED_VERSIONS[agent]
    if not supported.contains(version):
        raise HandoffError(
            f"{agent.value} version {version} is outside the supported range ({supported}).",
            code=HandoffErrorCode.UNSUPPORTED_VERSION,
        )

    return str(version)
