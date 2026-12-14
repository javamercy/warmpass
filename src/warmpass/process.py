"""Single subprocess boundary for Warmpass."""

import subprocess
from collections.abc import Mapping


def run_subprocess(
    command: list[str],
    *,
    timeout: int,
    check: bool,
    cwd: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command with closed stdin, UTF-8 output capture, and a required timeout."""
    return subprocess.run(
        command,
        timeout=timeout,
        check=check,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )


def open_subprocess(
    command: list[str],
    *,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.Popen[str]:
    """Start a subprocess with UTF-8 piped stdin, stdout, and stderr."""
    return subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
    )
